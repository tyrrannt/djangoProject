# -*- coding: utf-8 -*-
"""API-эндпоинты для привязки и отвязки MAX-бота в профиле сотрудника."""

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from max_app.models import MaxChat
from max_app.services.binding_service import (
    BINDING_TTL_SECONDS,
    build_binding_deep_link,
    build_qr_svg,
)


@login_required
@require_POST
def max_binding_create_api(request):
    """Генерирует одноразовую ссылку и локальный SVG QR-код для привязки MAX."""
    deep_link, bot_username = build_binding_deep_link(request.user.pk)
    if not deep_link:
        return JsonResponse(
            {
                "ok": False,
                "detail": "Имя бота MAX не настроено (переменная MAX_BOT_USERNAME в .env).",
            },
            status=400,
        )
    qr_svg = build_qr_svg(deep_link)
    return JsonResponse(
        {
            "ok": True,
            "deep_link": deep_link,
            "bot_username": bot_username,
            "qr_svg": qr_svg,
            "expires_in": BINDING_TTL_SECONDS,
        }
    )


@login_required
@require_POST
def max_binding_unlink_api(request):
    """Отвязывает MAX-аккаунт текущего пользователя и деактивирует MaxChat."""
    old_max_id = (getattr(request.user, "max_id", "") or "").strip()
    request.user.max_id = ""
    request.user.save(update_fields=["max_id"])
    if old_max_id:
        MaxChat.objects.filter(max_user_id=old_max_id).update(is_active=False)
    return JsonResponse({"ok": True})
