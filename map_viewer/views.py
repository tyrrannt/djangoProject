import logging
import math
import os
import sqlite3

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import cache_page
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated

from .models import MapSource

logger = logging.getLogger(__name__)

# Legacy offsets kept strictly for backward-compatible /api/maps/tile/ and /map/tile/ endpoints.
LEGACY_OFFSETS = {
    5: (2343, 1092), 6: (1171, 546), 7: (585, 273),
    8: (292, 136), 9: (146, 68), 10: (73, 34),
    11: (36, 17), 12: (18, 8),
}

EMPTY_TILE_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
    b'\x00\x00\x05\x00\x01\r\n\x2e\xe4\x00\x00\x00\x00IEND\xaeB`\x82'
)


def _resolve_map_path(map_source):
    """Resolve SQLite path safely inside MEDIA_ROOT/maps/."""
    maps_root = os.path.realpath(os.path.join(settings.MEDIA_ROOT, 'maps'))
    candidate = os.path.realpath(os.path.join(maps_root, map_source.db_filename))
    if os.path.commonpath([maps_root, candidate]) != maps_root:
        raise ValueError(f"Unsafe map path blocked: {map_source.db_filename}")
    return candidate


def _tile_to_latlon(xtile, ytile, zoom):
    """Convert OSM XYZ tile coordinate to (lat, lon) in WGS84."""
    n = 2.0 ** zoom
    lon = xtile / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * ytile / n))))
    return round(lat, 5), round(lon, 5)


def _get_map_metadata(map_source):
    """Compute and cache zoom range and geographic bounds for a SQLite tile DB."""
    try:
        db_path = _resolve_map_path(map_source)
    except ValueError as exc:
        logger.warning("%s", exc)
        return {'available': False, 'error': 'Недопустимый путь к файлу карты'}

    if not os.path.isfile(db_path):
        return {'available': False, 'error': 'Файл карты не найден'}

    try:
        mtime = int(os.path.getmtime(db_path))
    except OSError:
        mtime = 0

    cache_key = f"map_viewer_meta_v1:{map_source.id}:{mtime}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    meta = {'available': False, 'error': 'Нет данных тайлов'}
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT z, MIN(x), MAX(x), MIN(y), MAX(y) "
                "FROM tiles WHERE s=0 GROUP BY z ORDER BY z ASC"
            )
            rows = cur.fetchall()
            if rows:
                # Prefer highest available resolution (smallest db_z) for exact bounds.
                finest_db_z, min_x, max_x, min_y, max_y = rows[0]
                finest_z = 17 - finest_db_z
                north, west = _tile_to_latlon(min_x, min_y, finest_z)
                south, east = _tile_to_latlon(max_x + 1, max_y + 1, finest_z)

                leaf_zooms = [17 - r[0] for r in rows if 0 <= (17 - r[0]) <= 22]
                if leaf_zooms:
                    meta = {
                        'available': True,
                        'min_zoom': min(leaf_zooms),
                        'max_zoom': max(leaf_zooms),
                        'bounds': [[south, west], [north, east]],
                    }
    except sqlite3.Error as exc:
        logger.exception("Failed reading metadata for map %s (%s): %s", map_source.id, db_path, exc)
        meta = {'available': False, 'error': 'Ошибка чтения базы тайлов'}

    if meta.get('available'):
        cache.set(cache_key, meta, 60 * 60 * 24)
    return meta


def _read_tile(map_source, db_z, db_x, db_y):
    """Read a single PNG tile from SQLite in read-only mode."""
    db_path = _resolve_map_path(map_source)
    if not os.path.isfile(db_path):
        return None
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT image FROM tiles WHERE z=? AND x=? AND y=? AND s=0 LIMIT 1",
            (db_z, db_x, db_y),
        )
        row = cursor.fetchone()
        return bytes(row['image']) if row and row['image'] else None


def _tile_response(data):
    response = HttpResponse(data if data is not None else EMPTY_TILE_PNG, content_type="image/png")
    response["Cache-Control"] = "public, max-age=86400"
    return response


@login_required(login_url='/users/login/')
def map_index(request):
    maps = MapSource.objects.filter(is_active=True).order_by('id')
    maps_data = []
    souths, wests, norths, easts = [], [], [], []

    for m in maps:
        meta = _get_map_metadata(m)
        item = {
            'id': m.id,
            'name': m.name,
            'tile_url': f"/map/mercator/{m.id}/{{z}}/{{x}}/{{y}}/",
            'available': meta.get('available', False),
            'min_zoom': meta.get('min_zoom', 5),
            'max_zoom': meta.get('max_zoom', 12),
            'bounds': meta.get('bounds'),
            'error': meta.get('error'),
        }
        if item['available'] and item['bounds']:
            (s, w), (n, e) = item['bounds']
            souths.append(s)
            wests.append(w)
            norths.append(n)
            easts.append(e)
        maps_data.append(item)

    combined_bounds = None
    if souths:
        combined_bounds = [[min(souths), min(wests)], [max(norths), max(easts)]]

    context = {
        'maps': maps,
        'maps_data': maps_data,
        'combined_bounds': combined_bounds,
        'active_layers_count': sum(1 for item in maps_data if item['available']),
    }
    return render(request, 'map_viewer/index.html', context)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_maps_api(request):
    maps = MapSource.objects.filter(is_active=True).order_by('id')
    payload = []
    for m in maps:
        meta = _get_map_metadata(m)
        payload.append({
            'id': m.id,
            'name': m.name,
            'available': meta.get('available', False),
            'min_zoom': meta.get('min_zoom', 5),
            'max_zoom': meta.get('max_zoom', 12),
            'bounds': meta.get('bounds'),
        })
    return JsonResponse(payload, safe=False)


@login_required(login_url='/users/login/')
@cache_page(60 * 60 * 24)
def get_tile_mercator(request, map_id, z, x, y):
    """Serve Web Mercator (EPSG:3857) XYZ tiles directly from OsmAnd-indexed SQLite DB."""
    map_source = get_object_or_404(MapSource, id=map_id, is_active=True)
    if z < 0 or z > 22 or x < 0 or y < 0:
        return _tile_response(None)
    db_z = 17 - z
    try:
        data = _read_tile(map_source, db_z, x, y)
        return _tile_response(data)
    except (sqlite3.Error, ValueError) as exc:
        logger.warning("MERCATOR TILE ERROR map=%s z=%s x=%s y=%s: %s", map_id, z, x, y, exc)
        return HttpResponse(status=500)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_get_tile(request, map_id, z, x, y):
    map_source = get_object_or_404(MapSource, id=map_id, is_active=True)
    db_z = 17 - z
    min_x, min_y = LEGACY_OFFSETS.get(db_z, (0, 0))
    db_x = min_x + x
    db_y = min_y + y
    try:
        data = _read_tile(map_source, db_z, db_x, db_y)
        return _tile_response(data)
    except (sqlite3.Error, ValueError) as exc:
        logger.warning("API TILE ERROR map=%s z=%s x=%s y=%s: %s", map_id, z, x, y, exc)
        return HttpResponse(status=500)


@login_required(login_url='/users/login/')
@cache_page(60 * 60 * 24)
def get_tile(request, map_id, z, x, y):
    map_source = get_object_or_404(MapSource, id=map_id, is_active=True)
    db_z = 17 - z
    min_x, min_y = LEGACY_OFFSETS.get(db_z, (0, 0))
    db_x = min_x + x
    db_y = min_y + y
    try:
        data = _read_tile(map_source, db_z, db_x, db_y)
        return _tile_response(data)
    except (sqlite3.Error, ValueError) as exc:
        logger.warning("TILE ERROR map=%s z=%s x=%s y=%s: %s", map_id, z, x, y, exc)
        return HttpResponse(status=500)
