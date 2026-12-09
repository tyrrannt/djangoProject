"""Сервис аналитики и расчёта итогов корпоративных опросов."""

from collections import Counter
from typing import Any, Dict, List

from django.utils import timezone

from surveys_app.models import (
    Survey,
    SurveyAnswer,
    SurveyNotificationLog,
    SurveyParticipation,
    SurveyQuestion,
    SurveyResultAdjustment,
    SurveySubmission,
)


def _user_division_name(user) -> str:
    work_profile = getattr(user, "user_work_profile", None)
    division = getattr(work_profile, "divisions", None)
    return str(division) if division else "—"


def _user_display_name(user) -> str:
    if not user:
        return "—"
    full = f"{getattr(user, 'last_name', '')} {getattr(user, 'first_name', '')} {getattr(user, 'surname', '')}".strip()
    return full or str(user)


def build_survey_results(
    survey: Survey,
    include_participants_detail: bool = False,
    include_raw_counts: bool = False,
) -> Dict[str, Any]:
    """Формирует полную аналитику по опросу для веб-графиков, JSON API и Excel-отчёта."""
    audience_qs = survey.get_audience_queryset().select_related(
        "user_work_profile__divisions"
    )
    audience_users = list(audience_qs)
    raw_total_audience = len(audience_users)

    participations = list(
        SurveyParticipation.objects.filter(survey=survey)
        .select_related("user__user_work_profile__divisions")
        .order_by("-submitted_at")
    )
    participated_user_ids = {p.user_id for p in participations}
    raw_participated_count = len(participated_user_ids)

    adjustments_map: Dict[tuple, int] = {}
    has_adjustments = False
    if survey.allow_result_adjustment:
        for adj in SurveyResultAdjustment.objects.filter(survey=survey):
            adjustments_map[(adj.question_id, adj.choice_id, adj.is_other)] = (
                adj.adjusted_count
            )
        has_adjustments = bool(adjustments_map) or (
            survey.adjusted_participated_count is not None
        )

    if survey.allow_result_adjustment and survey.adjusted_participated_count is not None:
        participated_count = survey.adjusted_participated_count
        total_audience = max(raw_total_audience, participated_count)
    else:
        participated_count = raw_participated_count
        total_audience = raw_total_audience

    not_participated_count = max(total_audience - participated_count, 0)
    turnout_percent = (
        round((participated_count / total_audience) * 100, 1) if total_audience > 0 else 0.0
    )

    submissions = list(
        SurveySubmission.objects.filter(survey=survey)
        .select_related("user__user_work_profile__divisions")
        .prefetch_related("answers__selected_choices")
        .order_by("-submitted_at")
    )
    raw_total_submissions = len(submissions)
    total_submissions = (
        max(raw_total_submissions, participated_count)
        if (survey.allow_result_adjustment and survey.adjusted_participated_count is not None)
        else raw_total_submissions
    )

    # Индексируем ответы по question_id
    answers_by_question: Dict[int, List[SurveyAnswer]] = {}
    for sub in submissions:
        for ans in sub.answers.all():
            answers_by_question.setdefault(ans.question_id, []).append(ans)

    questions_data: List[Dict[str, Any]] = []
    questions = list(survey.questions.prefetch_related("choices").order_by("order", "id"))

    for q in questions:
        q_answers = answers_by_question.get(q.id, [])
        choice_counter: Counter = Counter()
        other_answers: List[Dict[str, str]] = []
        text_answers: List[Dict[str, str]] = []
        answered_count = 0

        for ans in q_answers:
            selected = list(ans.selected_choices.all())
            txt = (ans.text_answer or "").strip()
            has_content = bool(selected) or bool(txt)
            if not has_content:
                continue
            answered_count += 1

            sub = ans.submission
            author_name = (
                "Анонимно"
                if survey.is_anonymous or not sub.user
                else _user_display_name(sub.user)
            )
            submitted_str = (
                timezone.localtime(sub.submitted_at).strftime("%d.%m.%Y %H:%M")
                if sub.submitted_at
                else ""
            )

            if q.question_type == SurveyQuestion.TYPE_TEXT:
                if txt:
                    text_answers.append(
                        {
                            "text": txt,
                            "user_name": author_name,
                            "submitted_at": submitted_str,
                        }
                    )
            else:
                for ch in selected:
                    choice_counter[ch.id] += 1
                if q.allow_other and txt:
                    other_answers.append(
                        {
                            "text": txt,
                            "user_name": author_name,
                            "submitted_at": submitted_str,
                        }
                    )

        raw_answered_count = answered_count
        raw_other_count = len(other_answers)

        q_has_adj = False
        choice_eff_counts = []
        for ch in q.choices.all():
            raw_cnt = choice_counter.get(ch.id, 0)
            key = (q.id, ch.id, False)
            if key in adjustments_map:
                eff_cnt = adjustments_map[key]
                q_has_adj = True
            else:
                eff_cnt = raw_cnt
            choice_eff_counts.append((ch, raw_cnt, eff_cnt))

        other_key = (q.id, None, True)
        if q.allow_other and other_key in adjustments_map:
            other_count = adjustments_map[other_key]
            q_has_adj = True
        else:
            other_count = raw_other_count

        if q_has_adj:
            if q.question_type == SurveyQuestion.TYPE_SINGLE:
                answered_count = sum(ec for _, _, ec in choice_eff_counts) + (
                    other_count if q.allow_other else 0
                )
            else:
                all_eff = [ec for _, _, ec in choice_eff_counts] + (
                    [other_count] if q.allow_other else []
                )
                answered_count = max(
                    raw_answered_count,
                    survey.adjusted_participated_count or 0,
                    max(all_eff, default=0),
                )

        denom = answered_count if answered_count > 0 else 1
        choices_payload = []
        for ch, raw_cnt, eff_cnt in choice_eff_counts:
            pct = round((eff_cnt / denom) * 100, 1) if answered_count > 0 else 0.0
            ch_item: Dict[str, Any] = {
                "id": ch.id,
                "text": ch.text,
                "count": eff_cnt,
                "percent": pct,
            }
            if include_raw_counts:
                ch_item["raw_count"] = raw_cnt
            choices_payload.append(ch_item)

        other_percent = (
            round((other_count / denom) * 100, 1) if answered_count > 0 else 0.0
        )

        q_item: Dict[str, Any] = {
            "id": q.id,
            "order": q.order + 1,
            "text": q.text,
            "question_type": q.question_type,
            "question_type_label": q.get_question_type_display(),
            "is_required": q.is_required,
            "allow_other": q.allow_other,
            "answered_count": answered_count,
            "choices": choices_payload,
            "other_count": other_count,
            "other_percent": other_percent,
            "other_answers": other_answers,
            "text_answers": text_answers,
        }
        if include_raw_counts:
            q_item["raw_other_count"] = raw_other_count
        questions_data.append(q_item)

    payload: Dict[str, Any] = {
        "survey_id": survey.pk,
        "title": survey.title,
        "status": survey.status,
        "status_label": survey.status_label,
        "is_anonymous": survey.is_anonymous,
        "total_audience": total_audience,
        "participated_count": participated_count,
        "not_participated_count": not_participated_count,
        "turnout_percent": turnout_percent,
        "total_submissions": total_submissions,
        "updated_at": timezone.localtime(timezone.now()).strftime("%d.%m.%Y %H:%M:%S"),
        "questions": questions_data,
    }

    if include_raw_counts:
        payload["raw_participated_count"] = raw_participated_count
        payload["has_adjustments"] = has_adjustments
        payload["adjusted_participated_count"] = survey.adjusted_participated_count

    if include_participants_detail:
        participated_users = [
            {
                "id": p.user_id,
                "name": _user_display_name(p.user),
                "division": _user_division_name(p.user),
                "submitted_at": timezone.localtime(p.submitted_at).strftime(
                    "%d.%m.%Y %H:%M"
                ),
            }
            for p in participations
        ]
        pending_users = [
            {
                "id": u.pk,
                "name": _user_display_name(u),
                "division": _user_division_name(u),
                "email": u.email or "—",
            }
            for u in audience_users
            if u.pk not in participated_user_ids
        ]
        pending_users.sort(key=lambda item: item["name"])

        logs_qs = SurveyNotificationLog.objects.filter(survey=survey)
        notification_stats = {
            "total_sent": logs_qs.filter(is_success=True).count(),
            "total_failed": logs_qs.filter(is_success=False).count(),
            "invites_sent": logs_qs.filter(
                notification_type=SurveyNotificationLog.TYPE_INVITE, is_success=True
            ).count(),
            "reminders_sent": logs_qs.filter(
                notification_type=SurveyNotificationLog.TYPE_REMINDER, is_success=True
            ).count(),
            "invitations_sent_at": (
                timezone.localtime(survey.invitations_sent_at).strftime("%d.%m.%Y %H:%M")
                if survey.invitations_sent_at
                else None
            ),
        }

        detailed_rows: List[Dict[str, Any]] = []
        if not survey.is_anonymous:
            for sub in submissions:
                ans_map = {ans.question_id: ans for ans in sub.answers.all()}
                row_answers = []
                for q in questions:
                    ans = ans_map.get(q.id)
                    if not ans:
                        row_answers.append("—")
                        continue
                    parts = [ch.text for ch in ans.selected_choices.all()]
                    if (ans.text_answer or "").strip():
                        if q.question_type == SurveyQuestion.TYPE_TEXT:
                            parts.append(ans.text_answer.strip())
                        else:
                            parts.append(f"Свой вариант: {ans.text_answer.strip()}")
                    row_answers.append("; ".join(parts) if parts else "—")
                detailed_rows.append(
                    {
                        "user_name": _user_display_name(sub.user),
                        "division": _user_division_name(sub.user) if sub.user else "—",
                        "submitted_at": timezone.localtime(sub.submitted_at).strftime(
                            "%d.%m.%Y %H:%M"
                        ),
                        "answers": row_answers,
                    }
                )

        payload["participated_users"] = participated_users
        payload["pending_users"] = pending_users
        payload["notification_stats"] = notification_stats
        payload["detailed_rows"] = detailed_rows

    return payload
