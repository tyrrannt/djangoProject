"""Защищённая отдача пользовательских медиа-файлов (`/media/...`).

Блокирует неавторизованный доступ ко всем файлам в `MEDIA_ROOT` и проверяет
права доступа по расширяемому реестру резолверов (начиная с `contracts/`).
На продакшене передаёт отдачу файла Nginx через `X-Accel-Redirect` (`internal`).
"""

import mimetypes
import os
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect
from django.utils._os import safe_join
from django.views.decorators.http import require_GET

from contracts_app.models import Contract
from contracts_app.services.access import ContractAccessService
from core import logger


def _check_contract_file_access(user, rel_path: str) -> bool:
    """Проверяет право пользователя на просмотр файла договора по `ContractAccessService`."""
    if user.is_superuser:
        return True
    contracts = list(
        Contract.objects.filter(doc_file=rel_path).select_related(
            'parent_category',
            'contract_counteragent',
            'type_of_contract',
            'access',
        )
    )
    if not contracts:
        return False
    return any(ContractAccessService.can_view_contract(user, contract) for contract in contracts)


# Реестр проверок прав доступа по префиксу относительного пути в MEDIA_ROOT.
# В дальнейшем сюда легко добавляются правила для других разделов
# (например, ('docs/', ...), ('hr/', ...)).
MEDIA_ACCESS_RESOLVERS = [
    ('contracts/', _check_contract_file_access),
]

SENSITIVE_MEDIA_PREFIXES = (
    'contracts/',
)


def _is_browser_navigation(request) -> bool:
    """Определяет, что запрос сделан как прямой переход по URL в браузере."""
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return False
    if request.headers.get('Sec-Fetch-Mode') == 'navigate':
        return True
    accept = request.headers.get('Accept', '')
    return 'text/html' in accept and 'application/pdf' not in accept


@require_GET
def protected_media_view(request, path: str):
    """Проверяет аутентификацию и права доступа, затем отдаёт файл через Nginx или FileResponse."""
    rel_path = (path or '').replace('\\', '/').lstrip('/')
    if not rel_path:
        raise Http404('Файл не указан')

    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), rel_path)
    except SuspiciousFileOperation:
        logger.warning(f'Попытка обхода пути к медиа-файлу: {path!r} (пользователь: {request.user})')
        return HttpResponseForbidden('Недопустимый путь к файлу.')

    if not request.user.is_authenticated:
        logger.warning(f'Неавторизованный запрос медиа-файла: {rel_path}')
        if _is_browser_navigation(request):
            login_url = getattr(settings, 'LOGIN_URL', '/users/login/')
            return redirect(f'{login_url}?next={quote(request.get_full_path(), safe="/:?=&")}')
        return HttpResponseForbidden('Доступ запрещён: требуется аутентификация.')

    if not os.path.isfile(full_path):
        raise Http404('Файл не найден')

    for prefix, resolver in MEDIA_ACCESS_RESOLVERS:
        if rel_path.startswith(prefix):
            if not resolver(request.user, rel_path):
                logger.warning(f'Пользователь {request.user} получил отказ в доступе к файлу {rel_path}')
                return HttpResponseForbidden('Недостаточно прав для просмотра этого файла.')
            break

    content_type, _ = mimetypes.guess_type(full_path)
    content_type = content_type or 'application/octet-stream'
    filename = os.path.basename(full_path)
    use_x_accel = getattr(settings, 'USE_X_ACCEL_REDIRECT', not settings.DEBUG)

    if use_x_accel:
        accel_prefix = getattr(settings, 'PROTECTED_MEDIA_PREFIX', '/protected_media/').rstrip('/')
        response = HttpResponse(content_type=content_type)
        response['X-Accel-Redirect'] = f'{accel_prefix}/{quote(rel_path, safe="/")}'
        response['Content-Length'] = str(os.path.getsize(full_path))
    else:
        response = FileResponse(open(full_path, 'rb'), content_type=content_type)

    response['Content-Disposition'] = f"inline; filename*=UTF-8''{quote(filename)}"
    response['X-Content-Type-Options'] = 'nosniff'
    if rel_path.startswith(SENSITIVE_MEDIA_PREFIXES):
        response['Cache-Control'] = 'private, no-store'
    else:
        response['Cache-Control'] = 'private, max-age=3600'
    return response
