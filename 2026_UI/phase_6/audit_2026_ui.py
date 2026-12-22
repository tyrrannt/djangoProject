# -*- coding: utf-8 -*-
"""Автоматический финальный аудит модернизации интерфейса BARKOL 2026 UI (Фазы 1–6)."""

import argparse
import json
import os
import re
import sys
from typing import List, Tuple


def run_audit(project_dir: str) -> int:
    project_dir = os.path.abspath(project_dir)
    if project_dir not in sys.path:
        sys.path.insert(0, project_dir)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "djangoProject.settings")

    import django
    django.setup()

    from django.test import Client
    from django.test.utils import override_settings
    from customers_app.models import DataBaseUser

    user = DataBaseUser.objects.filter(is_superuser=True, is_active=True).first()
    if not user:
        user = DataBaseUser.objects.filter(is_staff=True, is_active=True).first()
    if not user:
        print("FAIL | Нет активного superuser/staff для проверки авторизованных страниц")
        return 1

    sample_staff = DataBaseUser.objects.filter(is_active=True).first()
    page_urls = [
        "/hr/order/",
        "/users/staff/",
        "/portal/templates/",
        f"/users/staff/{sample_staff.pk}/",
        "/hr/order/add/",
    ]

    required_tokens = [
        "Inter-Regular.woff2",
        "Inter-SemiBold.woff2",
        "customers_app/js/theme_boot.js",
        'name="htmx-config"',
        "customers_app/css/portal_tokens.css",
        "customers_app/css/portal_ui.css",
        "vendor/bootstrap-5.3.3/css/bootstrap.min.css",
        "vendor/bootstrap-5.3.3/js/bootstrap.bundle.min.js",
        "vendor/select2-bootstrap-5-theme/select2-bootstrap-5-theme.min.css",
        "customers_app/js/portal_toast.js",
        "customers_app/js/portal_shell.js",
        "portalCommandPaletteModal",
        "btn-theme-toggle",
        "sidebar-menu-filter",
        "portal-breadcrumb-bar",
        "vendor/datatables-2/js/dataTables.min.js",
        "customers_app/js/portal_dt_lazy_export.js",
        "vendor/flatpickr-4.6.13/flatpickr.min.js",
        "vendor/tom-select-2.4.3/tom-select.complete.min.js",
        "customers_app/js/portal_widgets.js",
        "vendor/htmx-2.0.4/htmx.min.js",
        "portal-toast-container",
    ]

    forbidden_tokens = [
        "hover.css",
        "animate.compat.css",
        "modernizr",
        "popper.min.js",
        "nanoscroller",
        "magnific-popup",
        "pnotify",
        "toastr.min",
        "ios7-switch",
        "LoadingOverlayApi",
        "examples.loading.overlay.js",
        "jquery.dataTables.min.js",
        "buttons.bootstrap4.min.js",
        "bootstrap-datepicker",
        "bootstrap-tagsinput",
        "admin_templates/vendor/htmx/htmx.min.js",
    ]

    results: List[Tuple[str, bool, str]] = []
    client = Client()
    client.force_login(user)

    with override_settings(ALLOWED_HOSTS=["*"], SECURE_SSL_REDIRECT=False):
        for url in page_urls:
            resp = client.get(url, HTTP_HOST="127.0.0.1", secure=True)
            if resp.status_code != 200:
                results.append((f"HTTP {url}", False, f"status={resp.status_code}"))
                continue

            html = resp.content.decode("utf-8")
            missing = [t for t in required_tokens if t not in html]
            legacy = [t for t in forbidden_tokens if t in html]

            ext_cdns = re.findall(
                r'<(?:script|link)[^>]+(?:src|href)=["\']https?://[^"\']+["\']',
                html,
                re.I,
            )
            sync_heavy = re.findall(
                r'<script[^>]+src=["\'][^"\']*(?:jszip|pdfmake|vfs_fonts)[^"\']*["\']',
                html,
                re.I,
            )
            head_match = re.search(r"<head>(.*?)</head>", html, re.DOTALL | re.I)
            inline_head_scripts = (
                re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", head_match.group(1), re.I)
                if head_match
                else ["<head> missing"]
            )
            htmx_defer = bool(re.search(r'<script[^>]+vendor/htmx-2\.0\.4/htmx\.min\.js[^>]+defer', html))

            ok = not missing and not legacy and not ext_cdns and not sync_heavy and not inline_head_scripts and htmx_defer
            detail_parts = []
            if missing:
                detail_parts.append(f"missing={missing}")
            if legacy:
                detail_parts.append(f"legacy={legacy}")
            if ext_cdns:
                detail_parts.append(f"external_cdn={len(ext_cdns)}")
            if sync_heavy:
                detail_parts.append(f"sync_export={sync_heavy}")
            if inline_head_scripts:
                detail_parts.append(f"inline_head_scripts={len(inline_head_scripts)}")
            if not htmx_defer:
                detail_parts.append("htmx_missing_defer")

            detail = "200 OK, 0 CDN, 0 legacy, CSP head clean" if ok else "; ".join(detail_parts)
            results.append((f"Page {url}", ok, detail))

        # Command Palette JSON API
        api_resp = client.get("/users/api/command-search/", {"q": "ав"}, HTTP_HOST="127.0.0.1", secure=True)
        api_ok = api_resp.status_code == 200 and isinstance(api_resp.json().get("results"), list)
        results.append(("API /users/api/command-search/", api_ok, f"status={api_resp.status_code}"))

        # Service Worker v2.0.1 + /wss/
        sw_resp = client.get("/sw.js", HTTP_HOST="127.0.0.1", secure=True)
        sw_text = sw_resp.content.decode("utf-8") if sw_resp.status_code == 200 else ""
        sw_ok = (
            sw_resp.status_code == 200
            and "barkol-pwa-v2.0.1" in sw_text
            and "/wss/" in sw_text
            and "/api/" in sw_text
        )
        results.append(("PWA /sw.js", sw_ok, f"status={sw_resp.status_code}, cache=barkol-pwa-v2.0.1, wss=True"))

        # Offline page
        off_resp = client.get("/offline/", HTTP_HOST="127.0.0.1", secure=True)
        results.append(("PWA /offline/", off_resp.status_code == 200, f"status={off_resp.status_code}"))

    # Web Manifest
    manifest_path = os.path.join(project_dir, "static", "manifest.json")
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
        m_ok = manifest.get("theme_color") == "#002b49" and len(manifest.get("shortcuts", [])) >= 3
        results.append(("PWA manifest.json", m_ok, f"icons={len(manifest.get('icons', []))}, shortcuts={len(manifest.get('shortcuts', []))}"))
    except Exception as exc:
        results.append(("PWA manifest.json", False, str(exc)))

    print("=" * 78)
    print("BARKOL 2026 UI — FINAL AUDIT REPORT")
    print("=" * 78)
    failed = 0
    for name, passed, info in results:
        status = "PASS" if passed else "FAIL"
        if not passed:
            failed += 1
        print(f"[{status}] {name:<34} | {info}")
    print("=" * 78)
    print(f"Total checks: {len(results)} | Passed: {len(results) - failed} | Failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BARKOL 2026 UI Audit")
    parser.add_argument("--project-dir", default=r"C:\barkol", help="Путь к корню проекта Django")
    args = parser.parse_args()
    sys.exit(run_audit(args.project_dir))
