import io
import json
from typing import Dict, List, Tuple

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from surveys_app.forms import SurveyForm
from surveys_app.models import (
    Survey,
    SurveyAnswer,
    SurveyChoice,
    SurveyParticipation,
    SurveyQuestion,
    SurveyResultAdjustment,
    SurveySubmission,
)
from surveys_app.services.analytics_service import build_survey_results
from surveys_app.services.excel_service import generate_survey_report_excel
from surveys_app.services.notification_service import send_survey_invitations


SURVEY_INITIATORS_GROUP = "Инициаторы опроса"


def can_create_survey(user) -> bool:
    """Проверяет право создания опросов: суперпользователь, группа «Инициаторы опроса» или право add_survey."""
    if not user or not user.is_authenticated:
        return False
    return (
        user.is_superuser
        or user.has_perm("surveys_app.add_survey")
        or user.groups.filter(name=SURVEY_INITIATORS_GROUP).exists()
    )


def _parse_and_validate_questions(raw_json: str) -> Tuple[List[Dict], List[str]]:
    """Парсит и валидирует JSON конструктора вопросов."""
    errors: List[str] = []
    if not raw_json or not raw_json.strip():
        return [], ["Добавьте хотя бы один вопрос опроса."]

    try:
        items = json.loads(raw_json)
    except (ValueError, TypeError):
        return [], ["Некорректный формат данных конструктора вопросов."]

    if not isinstance(items, list) or len(items) == 0:
        return [], ["Опрос должен содержать как минимум один вопрос."]

    valid_types = {
        SurveyQuestion.TYPE_SINGLE,
        SurveyQuestion.TYPE_MULTIPLE,
        SurveyQuestion.TYPE_TEXT,
    }
    parsed: List[Dict] = []

    for idx, q in enumerate(items, start=1):
        if not isinstance(q, dict):
            errors.append(f"Вопрос #{idx}: некорректная структура.")
            continue
        text = str(q.get("text") or "").strip()
        q_type = str(q.get("question_type") or SurveyQuestion.TYPE_SINGLE).strip()
        if q_type not in valid_types:
            q_type = SurveyQuestion.TYPE_SINGLE
        if not text:
            errors.append(f"Вопрос #{idx}: укажите текст вопроса.")

        is_required = bool(q.get("is_required", True))
        allow_other = bool(q.get("allow_other", False)) if q_type != SurveyQuestion.TYPE_TEXT else False

        raw_choices = q.get("choices") or []
        choices: List[Dict] = []
        if q_type in (SurveyQuestion.TYPE_SINGLE, SurveyQuestion.TYPE_MULTIPLE):
            for ch in raw_choices:
                if isinstance(ch, dict):
                    ch_text = str(ch.get("text") or "").strip()
                    ch_id = ch.get("id")
                else:
                    ch_text = str(ch or "").strip()
                    ch_id = None
                if ch_text:
                    choices.append({"id": ch_id, "text": ch_text[:300]})
            if len(choices) < 2:
                errors.append(
                    f"Вопрос #{idx} («{text or 'без названия'}»): укажите минимум 2 варианта ответа."
                )

        parsed.append(
            {
                "id": q.get("id"),
                "text": text[:500],
                "question_type": q_type,
                "is_required": is_required,
                "allow_other": allow_other,
                "choices": choices,
            }
        )

    return parsed, errors


def _save_survey_questions(survey: Survey, parsed_questions: List[Dict]) -> None:
    """Сохраняет вопросы и варианты ответов, сохраняя существующие ID при редактировании."""
    existing_questions = {q.id: q for q in survey.questions.prefetch_related("choices").all()}
    kept_q_ids = set()

    for q_order, q_data in enumerate(parsed_questions):
        q_id = q_data.get("id")
        try:
            q_id_int = int(q_id) if q_id not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            q_id_int = None

        if q_id_int and q_id_int in existing_questions:
            question = existing_questions[q_id_int]
            question.order = q_order
            question.text = q_data["text"]
            question.question_type = q_data["question_type"]
            question.is_required = q_data["is_required"]
            question.allow_other = q_data["allow_other"]
            question.save()
        else:
            question = SurveyQuestion.objects.create(
                survey=survey,
                order=q_order,
                text=q_data["text"],
                question_type=q_data["question_type"],
                is_required=q_data["is_required"],
                allow_other=q_data["allow_other"],
            )
        kept_q_ids.add(question.id)

        existing_choices = {c.id: c for c in question.choices.all()}
        kept_c_ids = set()
        if q_data["question_type"] != SurveyQuestion.TYPE_TEXT:
            for c_order, c_data in enumerate(q_data["choices"]):
                c_id = c_data.get("id")
                try:
                    c_id_int = int(c_id) if c_id not in (None, "", 0, "0") else None
                except (TypeError, ValueError):
                    c_id_int = None

                if c_id_int and c_id_int in existing_choices:
                    choice = existing_choices[c_id_int]
                    choice.order = c_order
                    choice.text = c_data["text"]
                    choice.save()
                else:
                    choice = SurveyChoice.objects.create(
                        question=question,
                        order=c_order,
                        text=c_data["text"],
                    )
                kept_c_ids.add(choice.id)

        question.choices.exclude(id__in=kept_c_ids).delete()

    survey.questions.exclude(id__in=kept_q_ids).delete()


def _serialize_questions_for_builder(survey: Survey) -> List[Dict]:
    result = []
    for q in survey.questions.prefetch_related("choices").order_by("order", "id"):
        result.append(
            {
                "id": q.id,
                "text": q.text,
                "question_type": q.question_type,
                "is_required": q.is_required,
                "allow_other": q.allow_other,
                "choices": [
                    {"id": c.id, "text": c.text}
                    for c in q.choices.order_by("order", "id")
                ],
            }
        )
    return result


@login_required
def survey_list(request):
    """Реестр опросов с фильтрацией по правам видимости, статусам и KPI-сводкой."""
    user = request.user
    status_filter = request.GET.get("status", "all")

    all_surveys = (
        Survey.objects.select_related("initiator")
        .prefetch_related("responsibles", "audience_divisions", "audience_users", "questions")
        .all()
    )

    participated_survey_ids = set(
        SurveyParticipation.objects.filter(user=user).values_list("survey_id", flat=True)
    )

    visible_cards = []
    kpi = {
        "total": 0,
        "active": 0,
        "pending_my_vote": 0,
        "completed": 0,
        "scheduled": 0,
    }

    for s in all_surveys:
        if not s.can_view(user):
            continue
        is_mgr = s.is_manager(user)
        in_aud = s.is_in_audience(user)
        has_voted = s.pk in participated_survey_ids
        st = s.status

        kpi["total"] += 1
        if st == Survey.STATUS_ACTIVE:
            kpi["active"] += 1
            if in_aud and not has_voted:
                kpi["pending_my_vote"] += 1
        elif st == Survey.STATUS_COMPLETED:
            kpi["completed"] += 1
        elif st in (Survey.STATUS_SCHEDULED, Survey.STATUS_DRAFT):
            kpi["scheduled"] += 1

        total_aud = s.get_audience_queryset().count()
        part_cnt = s.participations.count()
        if s.allow_result_adjustment and s.adjusted_participated_count is not None:
            part_cnt = s.adjusted_participated_count
            total_aud = max(total_aud, part_cnt)
        turnout = round((part_cnt / total_aud) * 100, 1) if total_aud > 0 else 0.0

        card = {
            "survey": s,
            "status": st,
            "status_label": s.status_label,
            "is_manager": is_mgr,
            "is_in_audience": in_aud,
            "has_voted": has_voted,
            "questions_count": s.questions.count(),
            "total_audience": total_aud,
            "participated_count": part_cnt,
            "turnout_percent": turnout,
            "can_view_results": s.can_view_results(user),
        }

        if status_filter == "active" and st != Survey.STATUS_ACTIVE:
            continue
        if status_filter == "pending" and not (
            st == Survey.STATUS_ACTIVE and in_aud and not has_voted
        ):
            continue
        if status_filter == "scheduled" and st not in (
            Survey.STATUS_SCHEDULED,
            Survey.STATUS_DRAFT,
        ):
            continue
        if status_filter == "completed" and st != Survey.STATUS_COMPLETED:
            continue
        if status_filter == "mine" and not is_mgr:
            continue

        visible_cards.append(card)

    return render(
        request,
        "surveys_app/survey_list.html",
        {
            "title": "Опросы",
            "survey_cards": visible_cards,
            "kpi": kpi,
            "status_filter": status_filter,
            "can_create_survey": can_create_survey(user),
        },
    )


@login_required
def survey_create(request):
    """Создание нового опроса с интерактивным конструктором вопросов."""
    if not can_create_survey(request.user):
        raise PermissionDenied(
            "Создание опросов доступно только участникам группы «Инициаторы опроса» "
            "или пользователям с правом добавления опросов."
        )
    default_questions = [
        {
            "id": None,
            "text": "",
            "question_type": SurveyQuestion.TYPE_SINGLE,
            "is_required": True,
            "allow_other": False,
            "choices": [{"id": None, "text": ""}, {"id": None, "text": ""}],
        }
    ]
    questions_errors: List[str] = []
    questions_initial = default_questions

    if request.method == "POST":
        form = SurveyForm(request.POST, user=request.user)
        raw_q_json = request.POST.get("questions_json", "")
        parsed_questions, questions_errors = _parse_and_validate_questions(raw_q_json)
        if parsed_questions:
            questions_initial = parsed_questions

        if form.is_valid() and not questions_errors:
            with transaction.atomic():
                survey = form.save(commit=False)
                if not request.user.is_superuser:
                    survey.initiator = request.user
                survey.save()
                form.save_m2m()
                _save_survey_questions(survey, parsed_questions)

            # Если опрос уже активен прямо сейчас и включена авторассылка — отправляем сразу
            if (
                survey.is_published
                and survey.auto_notify
                and survey.status == Survey.STATUS_ACTIVE
                and not survey.invitations_sent_at
            ):
                base_url = f"{request.scheme}://{request.get_host()}"
                stats = send_survey_invitations(survey, only_pending=False, base_url=base_url)
                messages.success(
                    request,
                    f"Опрос «{survey.title}» создан и запущен. Приглашения отправлены: {stats['sent']} чел.",
                )
            else:
                messages.success(request, f"Опрос «{survey.title}» успешно создан.")
            return redirect("surveys_app:survey_detail", pk=survey.pk)
    else:
        form = SurveyForm(user=request.user)

    return render(
        request,
        "surveys_app/survey_form.html",
        {
            "title": "Новый опрос",
            "form": form,
            "object": None,
            "questions_json_initial": json.dumps(questions_initial, ensure_ascii=False),
            "questions_errors": questions_errors,
            "has_submissions": False,
        },
    )


@login_required
def survey_edit(request, pk: int):
    """Редактирование опроса и конструктора вопросов (только инициатор, ответственные, суперпользователь)."""
    survey = get_object_or_404(Survey, pk=pk)
    if not survey.is_manager(request.user):
        raise PermissionDenied("Редактирование опроса доступно только инициатору и ответственным лицам.")

    questions_errors: List[str] = []
    questions_initial = _serialize_questions_for_builder(survey) or [
        {
            "id": None,
            "text": "",
            "question_type": SurveyQuestion.TYPE_SINGLE,
            "is_required": True,
            "allow_other": False,
            "choices": [{"id": None, "text": ""}, {"id": None, "text": ""}],
        }
    ]

    if request.method == "POST":
        form = SurveyForm(request.POST, instance=survey, user=request.user)
        raw_q_json = request.POST.get("questions_json", "")
        parsed_questions, questions_errors = _parse_and_validate_questions(raw_q_json)
        if parsed_questions:
            questions_initial = parsed_questions

        if form.is_valid() and not questions_errors:
            with transaction.atomic():
                updated = form.save()
                _save_survey_questions(updated, parsed_questions)
            messages.success(request, f"Изменения в опросе «{updated.title}» сохранены.")
            return redirect("surveys_app:survey_detail", pk=updated.pk)
    else:
        form = SurveyForm(instance=survey, user=request.user)

    return render(
        request,
        "surveys_app/survey_form.html",
        {
            "title": f"Редактирование опроса: {survey.title}",
            "form": form,
            "object": survey,
            "questions_json_initial": json.dumps(questions_initial, ensure_ascii=False),
            "questions_errors": questions_errors,
            "has_submissions": survey.submissions.exists(),
        },
    )


@login_required
def survey_detail(request, pk: int):
    """Карточка опроса: прохождение, результаты с графиками Chart.js 4 и панель участников."""
    survey = get_object_or_404(
        Survey.objects.select_related("initiator").prefetch_related(
            "responsibles", "audience_divisions", "audience_users", "questions__choices"
        ),
        pk=pk,
    )
    if not survey.can_view(request.user):
        raise PermissionDenied("У вас нет доступа к этому опросу или время его начала ещё не наступило.")

    is_manager = survey.is_manager(request.user)
    is_in_audience = survey.is_in_audience(request.user)
    can_vote = survey.can_vote(request.user)
    can_view_results = survey.can_view_results(request.user)
    can_adjust_results = survey.can_adjust_results(request.user)
    participation = SurveyParticipation.objects.filter(
        survey=survey, user=request.user
    ).first()
    can_submit_now = can_vote and (participation is None or survey.allow_revote)

    # Если пользователь уже голосовал и ответы можно загрузить (открытый опрос или анонимный с allow_revote)
    existing_answers_map: Dict[int, Dict] = {}
    if participation:
        sub = None
        if not survey.is_anonymous:
            sub = (
                SurveySubmission.objects.filter(survey=survey, user=request.user)
                .prefetch_related("answers__selected_choices")
                .first()
            )
        elif survey.allow_revote:
            token = survey.make_anonymous_token(request.user)
            sub = (
                SurveySubmission.objects.filter(survey=survey, anonymous_token=token)
                .prefetch_related("answers__selected_choices")
                .first()
            )
        if sub:
            for ans in sub.answers.all():
                existing_answers_map[ans.question_id] = {
                    "choice_ids": list(ans.selected_choices.values_list("id", flat=True)),
                    "text_answer": ans.text_answer or "",
                }

    results = (
        build_survey_results(
            survey,
            include_participants_detail=is_manager,
            include_raw_counts=can_adjust_results,
        )
        if can_view_results
        else None
    )

    total_audience = (
        results["total_audience"] if results else survey.get_audience_queryset().count()
    )
    participated_count = (
        results["participated_count"] if results else survey.participations.count()
    )
    turnout_percent = (
        results["turnout_percent"]
        if results
        else (round((participated_count / total_audience) * 100, 1) if total_audience > 0 else 0.0)
    )

    # Определяем активную вкладку по умолчанию
    requested_tab = request.GET.get("tab", "")
    if requested_tab == "results" and can_view_results:
        active_tab = "results"
    elif requested_tab == "participants" and is_manager:
        active_tab = "participants"
    elif survey.status == Survey.STATUS_COMPLETED and can_view_results:
        active_tab = "results"
    else:
        active_tab = "survey"

    questions_list = []
    for q in survey.questions.all():
        prev = existing_answers_map.get(q.id, {"choice_ids": [], "text_answer": ""})
        questions_list.append(
            {
                "obj": q,
                "selected_ids": prev["choice_ids"],
                "text_answer": prev["text_answer"],
            }
        )

    return render(
        request,
        "surveys_app/survey_detail.html",
        {
            "title": survey.title,
            "survey": survey,
            "questions_list": questions_list,
            "is_manager": is_manager,
            "is_in_audience": is_in_audience,
            "can_vote": can_vote,
            "can_submit_now": can_submit_now,
            "can_view_results": can_view_results,
            "can_adjust_results": can_adjust_results,
            "participation": participation,
            "total_audience": total_audience,
            "participated_count": participated_count,
            "turnout_percent": turnout_percent,
            "results": results,
            "results_json": json.dumps(results, ensure_ascii=False) if results else "null",
            "active_tab": active_tab,
            "can_delete": request.user.is_superuser or request.user.pk == survey.initiator_id,
        },
    )


@login_required
@require_POST
def survey_vote(request, pk: int):
    """Сохраняет ответы участника опроса с соблюдением анонимности и условий переголосования."""
    survey = get_object_or_404(
        Survey.objects.prefetch_related("questions__choices"), pk=pk
    )
    if not survey.can_vote(request.user):
        messages.error(request, "Голосование по этому опросу недоступно.")
        return redirect("surveys_app:survey_detail", pk=survey.pk)

    existing_participation = SurveyParticipation.objects.filter(
        survey=survey, user=request.user
    ).first()
    if existing_participation and not survey.allow_revote:
        messages.warning(
            request, "Вы уже приняли участие в этом опросе. Изменение ответа запрещено."
        )
        return redirect("surveys_app:survey_detail", pk=survey.pk)

    questions = list(survey.questions.order_by("order", "id"))
    collected_answers = []
    validation_errors = []

    for idx, q in enumerate(questions, start=1):
        valid_choice_ids = set(q.choices.values_list("id", flat=True))
        selected_ids: List[int] = []
        text_val = ""

        if q.question_type == SurveyQuestion.TYPE_TEXT:
            text_val = (request.POST.get(f"q_{q.id}_text") or "").strip()
            if q.is_required and not text_val:
                validation_errors.append(f"Вопрос №{idx} обязателен для ответа.")
        elif q.question_type == SurveyQuestion.TYPE_SINGLE:
            raw_choice = (request.POST.get(f"q_{q.id}") or "").strip()
            other_text = (request.POST.get(f"q_{q.id}_other") or "").strip()
            if raw_choice == "__other__" and q.allow_other:
                text_val = other_text
            elif raw_choice:
                try:
                    cid = int(raw_choice)
                    if cid in valid_choice_ids:
                        selected_ids = [cid]
                except ValueError:
                    pass
            if q.is_required and not selected_ids and not text_val:
                validation_errors.append(f"Вопрос №{idx}: выберите вариант ответа.")
        else:  # multiple
            raw_list = request.POST.getlist(f"q_{q.id}")
            other_text = (request.POST.get(f"q_{q.id}_other") or "").strip()
            for item in raw_list:
                if item == "__other__" and q.allow_other:
                    if other_text:
                        text_val = other_text
                    continue
                try:
                    cid = int(item)
                    if cid in valid_choice_ids:
                        selected_ids.append(cid)
                except ValueError:
                    pass
            if q.allow_other and other_text and not text_val:
                text_val = other_text
            if q.is_required and not selected_ids and not text_val:
                validation_errors.append(f"Вопрос №{idx}: выберите хотя бы один вариант ответа.")

        collected_answers.append((q, selected_ids, text_val))

    if validation_errors:
        for err in validation_errors:
            messages.error(request, err)
        return redirect("surveys_app:survey_detail", pk=survey.pk)

    with transaction.atomic():
        if existing_participation:
            existing_participation.updated_at = timezone.now()
            existing_participation.save(update_fields=["updated_at"])
        else:
            SurveyParticipation.objects.create(survey=survey, user=request.user)

        submission = None
        if survey.is_anonymous:
            anon_token = survey.make_anonymous_token(request.user) if survey.allow_revote else ""
            if existing_participation and anon_token:
                submission = SurveySubmission.objects.filter(
                    survey=survey, anonymous_token=anon_token
                ).first()
            if submission is None:
                submission = SurveySubmission.objects.create(
                    survey=survey,
                    user=None,
                    anonymous_token=anon_token,
                )
            else:
                submission.updated_at = timezone.now()
                submission.save(update_fields=["updated_at"])
        else:
            submission, created = SurveySubmission.objects.get_or_create(
                survey=survey,
                user=request.user,
            )
            if not created:
                submission.updated_at = timezone.now()
                submission.save(update_fields=["updated_at"])

        for q, selected_ids, text_val in collected_answers:
            ans, _ = SurveyAnswer.objects.update_or_create(
                submission=submission,
                question=q,
                defaults={"text_answer": text_val},
            )
            ans.selected_choices.set(selected_ids)

    messages.success(
        request,
        "Ваш ответ обновлён. Спасибо за участие!"
        if existing_participation
        else "Спасибо! Ваши ответы успешно сохранены.",
    )
    return redirect("surveys_app:survey_detail", pk=survey.pk)


@login_required
def survey_results_json(request, pk: int):
    """JSON API для обновления графиков Chart.js 4 и статистики в реальном времени."""
    survey = get_object_or_404(Survey, pk=pk)
    if not survey.can_view_results(request.user):
        return JsonResponse({"error": "Доступ к результатам ограничен."}, status=403)
    data = build_survey_results(
        survey, include_participants_detail=survey.is_manager(request.user)
    )
    return JsonResponse(data)


@login_required
@require_POST
def survey_adjust_results(request, pk: int):
    """Опциональная ручная корректировка итогов опроса (только инициатор или суперпользователь)."""
    survey = get_object_or_404(
        Survey.objects.prefetch_related("questions__choices"), pk=pk
    )
    if not survey.can_adjust_results(request.user):
        raise PermissionDenied(
            "Корректировка итогов отключена для этого опроса или доступна только его инициатору."
        )

    action = (request.POST.get("action") or "save").strip()
    if action == "reset":
        with transaction.atomic():
            SurveyResultAdjustment.objects.filter(survey=survey).delete()
            survey.adjusted_participated_count = None
            survey.save(update_fields=["adjusted_participated_count"])
        messages.success(
            request, "Корректировки сброшены. Восстановлены фактические итоги опроса."
        )
        return redirect(f"{survey.get_absolute_url()}?tab=results")

    with transaction.atomic():
        raw_part = (request.POST.get("adjusted_participated_count") or "").strip()
        if raw_part == "":
            survey.adjusted_participated_count = None
        else:
            try:
                survey.adjusted_participated_count = max(0, int(raw_part))
            except ValueError:
                pass
        survey.save(update_fields=["adjusted_participated_count"])

        for q in survey.questions.all():
            if q.question_type == SurveyQuestion.TYPE_TEXT:
                continue
            for ch in q.choices.all():
                raw_val = (request.POST.get(f"adj_choice_{ch.id}") or "").strip()
                if raw_val == "":
                    SurveyResultAdjustment.objects.filter(
                        survey=survey, question=q, choice=ch, is_other=False
                    ).delete()
                else:
                    try:
                        val = max(0, int(raw_val))
                    except ValueError:
                        continue
                    SurveyResultAdjustment.objects.update_or_create(
                        question=q,
                        choice=ch,
                        is_other=False,
                        defaults={"survey": survey, "adjusted_count": val},
                    )
            if q.allow_other:
                raw_other = (request.POST.get(f"adj_other_{q.id}") or "").strip()
                if raw_other == "":
                    SurveyResultAdjustment.objects.filter(
                        survey=survey, question=q, is_other=True
                    ).delete()
                else:
                    try:
                        val = max(0, int(raw_other))
                    except ValueError:
                        continue
                    SurveyResultAdjustment.objects.update_or_create(
                        question=q,
                        is_other=True,
                        defaults={"survey": survey, "choice": None, "adjusted_count": val},
                    )

    messages.success(request, "Итоговые показатели опроса обновлены.")
    return redirect(f"{survey.get_absolute_url()}?tab=results")


@login_required
def survey_export_excel(request, pk: int):
    """Выгрузка итогов опроса в Excel (.xlsx)."""
    survey = get_object_or_404(Survey, pk=pk)
    if not survey.can_view_results(request.user):
        raise PermissionDenied("У вас нет прав на выгрузку отчёта по этому опросу.")

    wb = generate_survey_report_excel(
        survey, include_participants=survey.is_manager(request.user)
    )
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"survey_{survey.pk}_report.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_POST
def survey_send_notifications(request, pk: int):
    """Ручная рассылка приглашений или напоминаний непрошедшим сотрудникам."""
    survey = get_object_or_404(Survey, pk=pk)
    if not survey.is_manager(request.user):
        raise PermissionDenied("Рассылка уведомлений доступна только инициатору и ответственным.")

    mode = request.POST.get("mode", "invite")
    only_pending = mode == "reminder"
    base_url = f"{request.scheme}://{request.get_host()}"
    stats = send_survey_invitations(survey, only_pending=only_pending, base_url=base_url)

    label = "Напоминания непрошедшим" if only_pending else "Приглашения аудитории"
    messages.success(
        request,
        f"{label}: отправлено {stats['sent']}, пропущено {stats['skipped']}, ошибок {stats['failed']}.",
    )
    return redirect(f"{survey.get_absolute_url()}?tab=participants")


@login_required
@require_POST
def survey_delete(request, pk: int):
    """Удаление опроса (только инициатор или суперпользователь)."""
    survey = get_object_or_404(Survey, pk=pk)
    if not (request.user.is_superuser or request.user.pk == survey.initiator_id):
        raise PermissionDenied("Удалить опрос может только его инициатор или администратор.")
    title = survey.title
    survey.delete()
    messages.success(request, f"Опрос «{title}» удалён.")
    return redirect("surveys_app:survey_list")
