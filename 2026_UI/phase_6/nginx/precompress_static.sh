#!/usr/bin/env bash
set -euo pipefail

# Предсжатие статики после python manage.py collectstatic --noinput
# Использование: ./precompress_static.sh [/home/proxmox/djangoProject/staticfiles]

STATIC_DIR="${1:-/home/proxmox/djangoProject/staticfiles}"

if [[ ! -d "$STATIC_DIR" ]]; then
    echo "[ERROR] Директория статики не найдена: $STATIC_DIR" >&2
    exit 1
fi

echo "[1/2] Предсжатие Gzip (.gz) в $STATIC_DIR ..."
find "$STATIC_DIR" -type f -size +1024c \( -name "*.css" -o -name "*.js" -o -name "*.mjs" -o -name "*.svg" -o -name "*.json" -o -name "*.xml" -o -name "*.ftl" \) -exec gzip -9 -k -f {} +

if command -v brotli >/dev/null 2>&1; then
    echo "[2/2] Обнаружен brotli — генерация .br файлов ..."
    find "$STATIC_DIR" -type f -size +1024c \( -name "*.css" -o -name "*.js" -o -name "*.mjs" -o -name "*.svg" -o -name "*.json" -o -name "*.xml" -o -name "*.ftl" \) -exec brotli -f -k -q 11 {} +
else
    echo "[2/2] Утилита brotli не установлена (пропущено, используется gzip_static)."
fi

echo "Готово. Сжатых .gz файлов: $(find "$STATIC_DIR" -type f -name "*.gz" | wc -l)"
