# -*- coding: utf-8 -*-
"""Management-команда обновления справочного пособия «Регистрация в мессенджерах»."""

import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from library_app.models import HelpCategory, HelpTopic

HELP_TITLE = "Регистрация в мессенджерах"
ASSETS_DIR = Path(settings.BASE_DIR) / "library_app" / "help_assets" / "messengers"
ASSET_FILES = [
    "01_profile_bots_tab.png",
    "02_qr_modal.png",
    "03_bots_menu_compare.png",
    "04_notifications_and_unlink.png",
]

CUSTOM_CSS = """<style>
.help-msgr {
    color: var(--portal-text, #1e293b);
    line-height: 1.65;
}
.help-msgr h2 {
    margin-top: 2rem;
    margin-bottom: 0.75rem;
    padding-bottom: 0.45rem;
    border-bottom: 2px solid var(--portal-border, #e2e8f0);
    font-size: 1.35rem;
    font-weight: 700;
}
.help-msgr h3 {
    margin-top: 1.25rem;
    margin-bottom: 0.5rem;
    font-size: 1.1rem;
    font-weight: 700;
}
.help-msgr .help-toc {
    border: 1px solid var(--portal-border, #e2e8f0);
    background: var(--portal-surface, rgba(148, 163, 184, 0.08));
    border-radius: 12px;
    padding: 1rem 1.25rem;
    margin: 1rem 0 1.5rem;
}
.help-msgr .help-toc ul {
    margin: 0.5rem 0 0;
    padding-left: 1.25rem;
}
.help-msgr .help-step {
    border: 1px solid var(--portal-border, #e2e8f0);
    border-left: 4px solid #0088cc;
    background: var(--portal-surface, rgba(148, 163, 184, 0.06));
    border-radius: 10px;
    padding: 0.9rem 1.1rem;
    margin-bottom: 0.75rem;
}
.help-msgr .help-callout {
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-left: 4px solid #f59e0b;
    background: rgba(245, 158, 11, 0.1);
    border-radius: 10px;
    padding: 0.9rem 1.1rem;
    margin: 1rem 0;
}
.help-msgr .help-callout-sec {
    border: 1px solid rgba(22, 163, 74, 0.45);
    border-left: 4px solid #16a34a;
    background: rgba(22, 163, 74, 0.1);
    border-radius: 10px;
    padding: 0.9rem 1.1rem;
    margin: 1rem 0;
}
.help-msgr .help-figure {
    margin: 1.1rem 0 1.4rem;
    text-align: center;
}
.help-msgr .help-figure img {
    max-width: 100%;
    height: auto;
    border-radius: 12px;
    border: 1px solid var(--portal-border, #e2e8f0);
    box-shadow: 0 4px 16px rgba(15, 23, 42, 0.12);
}
.help-msgr .help-figure figcaption {
    margin-top: 0.45rem;
    font-size: 0.9rem;
    opacity: 0.8;
}
.help-msgr .help-table-wrap {
    overflow-x: auto;
    margin: 1rem 0;
}
.help-msgr table.help-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.95rem;
}
.help-msgr table.help-table th,
.help-msgr table.help-table td {
    border: 1px solid var(--portal-border, #e2e8f0);
    padding: 0.65rem 0.8rem;
    vertical-align: top;
}
.help-msgr table.help-table th {
    background: rgba(15, 76, 129, 0.1);
    font-weight: 700;
}
.help-msgr code {
    padding: 0.12rem 0.35rem;
    border-radius: 5px;
    background: rgba(148, 163, 184, 0.18);
    font-size: 0.92em;
}
@media (max-width: 576px) {
    .help-msgr h2 { font-size: 1.18rem; }
    .help-msgr table.help-table { font-size: 0.88rem; }
}
</style>"""

HTML_BODY = """<div class="help-msgr">
  <p>
    Корпоративный портал авиакомпании <strong>«БАРКОЛ»</strong> поддерживает два официальных мессенджера —
    <strong>Telegram</strong> (<code>@corp_user_bot</code>) и <strong>MAX</strong> (<code>@id7731246570_bot</code>,
    «Корпоративный портал»). Оба бота дают одинаковый доступ к задачам, служебным запискам, справочнику коллег,
    дням рождения, лётному плану, погоде на МПД и функциям локального AI.
  </p>

  <div class="help-toc">
    <strong>Содержание</strong>
    <ul>
      <li><a href="#where-to-bind">1. Где подключить мессенджеры на портале</a></li>
      <li><a href="#telegram-bind">2. Подключение Telegram-бота (@corp_user_bot)</a></li>
      <li><a href="#max-bind">3. Подключение MAX-бота (Корпоративный портал)</a></li>
      <li><a href="#features">4. Возможности ботов (сводная таблица)</a></li>
      <li><a href="#notifications">5. Настройка уведомлений и отвязка аккаунта</a></li>
      <li><a href="#faq">6. Частые вопросы (FAQ)</a></li>
    </ul>
  </div>

  <h2 id="where-to-bind">1. Где подключить мессенджеры на портале</h2>
  <div class="help-step">
    Откройте <strong>Профиль сотрудника</strong> на портале <code>corp.barkol.ru</code> (нажмите на своё имя в правом верхнем углу)
    и перейдите на вкладку <strong>«Боты и статистика»</strong>.
  </div>
  <p>
    Карточки привязки <strong>Telegram-бот</strong> и <strong>MAX-бот</strong> отображаются <strong>только владельцу профиля</strong>.
    Если мессенджер ещё не подключён, рядом с названием отображается статус <em>«Не подключён»</em>.
  </p>
  <figure class="help-figure">
    <img src="/media/uploads/help_messengers/01_profile_bots_tab.png" alt="Вкладка Боты и статистика в профиле сотрудника (ПДн скрыты)">
    <figcaption>Рис. 1. Вкладка «Боты и статистика» в личном кабинете сотрудника (все персональные данные скрыты).</figcaption>
  </figure>

  <h2 id="telegram-bind">2. Подключение Telegram-бота (@corp_user_bot)</h2>
  <p>Выберите любой удобный способ подключения:</p>
  <div class="help-step">
    <strong>Способ А — В 1 клик (с компьютера или телефона):</strong><br>
    Нажмите кнопку <strong>«Подключить в 1 клик»</strong> в карточке <em>Telegram-бот</em> → откроется чат с ботом
    <code>@corp_user_bot</code> → нажмите кнопку <strong>«Запустить»</strong> (или <code>Start</code>).
  </div>
  <div class="help-step">
    <strong>Способ Б — По QR-коду (если портал открыт на ПК, а Telegram на телефоне):</strong><br>
    Нажмите <strong>«QR-код для телефона»</strong>, наведите камеру смартфона на код, перейдите в Telegram и нажмите
    <strong>«Запустить»</strong>.
  </div>
  <div class="help-step">
    <strong>Способ В — Резервный код привязки (УИН):</strong><br>
    Если ссылка не открывается, раскройте пункт <em>«Резервный код привязки (УИН)»</em> под кнопками, скопируйте код
    и отправьте его обычным сообщением в чат <code>@corp_user_bot</code>.
  </div>
  <figure class="help-figure">
    <img src="/media/uploads/help_messengers/02_qr_modal.png" alt="Окно QR-кода для привязки Telegram и MAX">
    <figcaption>Рис. 2. Подключение по одноразовому QR-коду (демо-изображение, токен привязки скрыт).</figcaption>
  </figure>
  <div class="help-callout">
    <strong>⏱ Важно:</strong> одноразовая ссылка и QR-код действуют <strong>10 минут</strong> и срабатывают ровно один раз.
    Если время истекло — просто нажмите кнопку на портале ещё раз.
  </div>
  <h3>Подписка на корпоративный Telegram-канал</h3>
  <p>
    После привязки откройте в боте раздел <strong>«Профиль»</strong> и нажмите кнопку <strong>«Канал БАРКОЛ»</strong> —
    бот выдаст персональную пригласительную ссылку в закрытый канал компании.
  </p>

  <h2 id="max-bind">3. Подключение MAX-бота (Корпоративный портал)</h2>
  <p>
    Привязка мессенджера <strong>MAX</strong> выполняется точно так же, как и Telegram, на вкладке
    <strong>«Боты и статистика»</strong> в карточке <strong>«MAX-бот»</strong>:
  </p>
  <div class="help-step">
    <strong>1.</strong> Нажмите <strong>«Подключить в 1 клик»</strong> (или <strong>«QR-код для телефона»</strong>).<br>
    <strong>2.</strong> В открывшемся чате бота <strong>«Корпоративный портал»</strong> (<code>@id7731246570_bot</code>) нажмите <strong>«Начать»</strong>.<br>
    <strong>3.</strong> Дождитесь сообщения <em>«✅ Аккаунт успешно привязан!»</em> и главного меню. Обновите страницу профиля —
    статус сменится на <em>«Подключён»</em>.
  </div>
  <p>
    <strong>Резервный способ:</strong> скопируйте УИН из блока <em>«Резервный код привязки (УИН)»</em> в карточке MAX-бота
    и отправьте его боту текстовым сообщением.
  </p>
  <p>
    В MAX поддерживаются и кнопки меню, и текстовые команды — введите символ <code>/</code> в поле ввода, чтобы увидеть список:
    <code>/menu</code>, <code>/tasks</code>, <code>/memos</code>, <code>/contacts</code>, <code>/birthdays</code>,
    <code>/flight</code>, <code>/profile</code>, <code>/help</code>.
  </p>

  <h2 id="features">4. Возможности ботов</h2>
  <p>Оба бота предоставляют единый набор корпоративных сервисов прямо со смартфона:</p>
  <figure class="help-figure">
    <img src="/media/uploads/help_messengers/03_bots_menu_compare.png" alt="Главное меню Telegram-бота и MAX-бота (ПДн скрыты)">
    <figcaption>Рис. 3. Сравнение главного меню в Telegram (слева) и MAX (справа). Имя сотрудника скрыто.</figcaption>
  </figure>
  <div class="help-table-wrap">
    <table class="help-table">
      <thead>
        <tr>
          <th style="width:26%;">Раздел</th>
          <th>Что доступно</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><strong>Задачи</strong></td>
          <td>Вкладки «Мои» и «Я поставил», карточка поручения, быстрые действия: <em>В работу</em>, <em>На проверку</em>, <em>Завершить</em>, <em>Вернуть</em>, ссылка на портал.</td>
        </tr>
        <tr>
          <td><strong>Служебные записки (СЗ)</strong></td>
          <td>Вкладки «На согласование» (для согласующих), «Мои СЗ» и «Архив» (группировка <em>Год → Месяц → Список</em>). Прямое согласование и отклонение СЗ в боте.</td>
        </tr>
        <tr>
          <td><strong>Справочник коллег</strong></td>
          <td>Поиск по ФИО, должности или телефону и просмотр по подразделениям (с реальным количеством сотрудников). В списке отображается формат <code>Фамилия И.О. - вн. Телефон</code>.</td>
        </tr>
        <tr>
          <td><strong>Дни рождения</strong></td>
          <td>Календарь на <em>Сегодня</em>, <em>7 дней</em> и <em>Месяц</em> с группировкой по датам.</td>
        </tr>
        <tr>
          <td><strong>✈ Лётный план / МПД</strong></td>
          <td>Мои назначения, периодические проверки / ЛПК, погода по МПД или коду ICAO, обзор МПД (при наличии прав).</td>
        </tr>
        <tr>
          <td><strong>⚙ Профиль</strong></td>
          <td>Должность, подразделение, стаж, табельный номер, контакты, управление уведомлениями и отвязка аккаунта.</td>
        </tr>
        <tr>
          <td><strong>БАРКОЛ AI</strong></td>
          <td>Отправьте <strong>голосовое сообщение</strong> → расшифровка Whisper и формирование задачи в 1 клик. Отправьте <strong>фото документа</strong> → распознавание таблицы, текста или краткой сути.</td>
        </tr>
      </tbody>
    </table>
  </div>

  <h2 id="notifications">5. Настройка уведомлений и отвязка аккаунта</h2>
  <p>
    Уведомления настраиваются <strong>независимо</strong> для Telegram и MAX. Вы можете, например, получать задачи в MAX,
    а служебные записки — в обоих мессенджерах.
  </p>
  <figure class="help-figure">
    <img src="/media/uploads/help_messengers/04_notifications_and_unlink.png" alt="Настройка уведомлений и отвязка аккаунта (ПДн скрыты)">
    <figcaption>Рис. 4. Слева — переключатели уведомлений в боте; справа — управление подключением на портале (ID скрыт).</figcaption>
  </figure>
  <div class="help-step">
    <strong>Как настроить уведомления:</strong> откройте в боте <strong>Профиль → Настройки уведомлений</strong>
    и нажимайте на нужную категорию (<em>Задачи и поручения</em>, <em>Служебные записки</em>, <em>Дни рождения</em>),
    чтобы включить (<code>✅</code>) или отключить (<code>❌</code>) её.
  </div>
  <div class="help-step">
    <strong>Как отвязать мессенджер:</strong> это можно сделать как в самом боте
    (<em>Профиль → Отвязать аккаунт</em>), так и на портале во вкладке <strong>«Боты и статистика»</strong>
    (кнопка <em>«Отвязать Telegram»</em> / <em>«Отвязать MAX»</em>).
  </div>
  <div class="help-callout-sec">
    <strong>Безопасность и защита персональных данных:</strong>
    <ul style="margin:0.4rem 0 0;padding-left:1.2rem;">
      <li>Ссылки и QR-коды привязки подписаны криптографически, одноразовые и действуют 10 минут.</li>
      <li>При увольнении сотрудника (<code>is_active=False</code>) доступ в обоих ботах и рассылки отключаются автоматически.</li>
      <li>Личные номера телефонов коллег в справочнике видны только администраторам и сотрудникам с расширенными правами.</li>
      <li>Все функции AI (голос и фото) обрабатываются на локальном сервере компании без передачи данных во внешние облака.</li>
    </ul>
  </div>

  <h2 id="faq">6. Частые вопросы (FAQ)</h2>
  <p><strong>Бот пишет «Аккаунт не привязан», хотя я раньше пользовался.</strong><br>
     Возможно, Вы случайно отвязали аккаунт или сменили профиль. Перейдите в <em>Профиль → Боты и статистика</em> и подключите заново в 1 клик.</p>
  <p><strong>Можно ли подключить и Telegram, и MAX одновременно?</strong><br>
     Да, оба бота работают независимо и не мешают друг другу.</p>
  <p><strong>Ссылка или QR-код не срабатывает.</strong><br>
     Срок действия ссылки — 10 минут. Закройте окно, нажмите «Подключить в 1 клик» / «QR-код для телефона» повторно либо воспользуйтесь резервным кодом (УИН).</p>
  <p><strong>Не приходят уведомления о задачах или СЗ.</strong><br>
     Проверьте раздел <em>Профиль → Настройки уведомлений</em> в нужном боте — возможно, категория отключена (<code>❌</code>).</p>
  <p><strong>Голосовое или фото не распознаётся.</strong><br>
     Убедитесь, что не отправлен слишком большой файл и локальный сервер БАРКОЛ AI сейчас онлайн. При повторяющейся ошибке обратитесь в ИА отдел.</p>
</div>
"""


class Command(BaseCommand):
    help = "Создаёт или обновляет справочное пособие «Регистрация в мессенджерах» с обезличенными иллюстрациями."

    def add_arguments(self, parser):
        parser.add_argument("--pk", type=int, default=4, help="PK записи HelpTopic для обновления (по умолчанию 4)")
        parser.add_argument(
            "--create-new",
            action="store_true",
            help="Создать новую запись HelpTopic вместо обновления существующей",
        )

    def handle(self, *args, **options):
        if not ASSETS_DIR.is_dir():
            self.stderr.write(self.style.ERROR(f"Не найдена папка с иллюстрациями: {ASSETS_DIR}"))
            return

        media_target = Path(settings.MEDIA_ROOT) / "uploads" / "help_messengers"
        media_target.mkdir(parents=True, exist_ok=True)
        for fname in ASSET_FILES:
            src = ASSETS_DIR / fname
            if not src.is_file():
                self.stderr.write(self.style.ERROR(f"Отсутствует файл иллюстрации: {src}"))
                return
            shutil.copy2(src, media_target / fname)
        self.stdout.write(self.style.SUCCESS(f"Иллюстрации скопированы в {media_target}"))

        category = HelpCategory.objects.filter(title__icontains="Документ").first() or HelpCategory.objects.first()

        if options["create_new"]:
            topic = HelpTopic.objects.create(
                title=HELP_TITLE,
                category=category,
                text=HTML_BODY,
                custom_css=CUSTOM_CSS,
            )
            self.stdout.write(self.style.SUCCESS(f"Создана новая статья HelpTopic pk={topic.pk}: «{topic.title}»"))
        else:
            pk = options["pk"]
            topic = HelpTopic.objects.filter(pk=pk).first()
            if topic is None:
                topic = HelpTopic(pk=pk, title=HELP_TITLE, category=category)
            else:
                topic.title = HELP_TITLE
                if not topic.category and category:
                    topic.category = category
            topic.text = HTML_BODY
            topic.custom_css = CUSTOM_CSS
            topic.save()
            self.stdout.write(self.style.SUCCESS(f"Обновлена статья HelpTopic pk={topic.pk}: «{topic.title}»"))
