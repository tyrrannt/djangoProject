# -*- coding: utf-8 -*-
"""Management-команда запуска корпоративного MAX-бота через Long Polling (без прокси)."""

import asyncio
import logging
import signal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from max_app.bot.client import MaxBotClient
from max_app.bot.dispatcher import MaxBotDispatcher

logger = logging.getLogger(__name__)


async def _run_polling(stop_event: asyncio.Event) -> None:
    client = MaxBotClient()
    dispatcher = MaxBotDispatcher(client)
    marker = None
    backoff = 1.0

    try:
        me = await client.get_me()
        bot_name = me.get("name") or me.get("username") or "MAX Bot"
        logger.info("[MaxBot] Успешная авторизация: %s (прямое подключение, без прокси)", bot_name)
        await client.clear_subscriptions()

        while not stop_event.is_set():
            try:
                data = await client.get_updates(marker=marker, timeout=30, limit=100)
                backoff = 1.0
                if "marker" in data and data["marker"] is not None:
                    marker = data["marker"]
                updates = data.get("updates") or []
                for upd in updates:
                    if isinstance(upd, dict):
                        await dispatcher.handle_update(upd)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("[MaxBot] Ошибка Long Polling: %s. Пауза %.1f с...", exc, backoff)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 30.0)
    finally:
        await client.close()
        logger.info("[MaxBot] Остановлен.")


class Command(BaseCommand):
    help = "Запускает корпоративного бота MAX в режиме Long Polling (напрямую, без прокси)"

    def handle(self, *args, **options):
        token = (getattr(settings, "MAX_BOT_TOKEN", "") or "").strip()
        if not token:
            raise CommandError("Не задана переменная MAX_BOT_TOKEN в .env / settings.py")

        self.stdout.write(self.style.SUCCESS("Запуск MAX-бота (Long Polling, без прокси)..."))

        async def _main():
            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                except NotImplementedError:
                    pass
            await _run_polling(stop_event)

        asyncio.run(_main())
