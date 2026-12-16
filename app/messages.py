"""Единственное место, где живёт весь пользовательский текст бота.

Секция на фичу. Константы — статичный текст, функции — текст с подстановками.
Хендлеры решают, *когда* показать сообщение; этот модуль — *как оно выглядит*.
"""

from __future__ import annotations

import html
from datetime import date

from app.domain.entities.day_plan import DayPlan
from app.domain.entities.field_mapping import FieldMapping
from app.domain.entities.task import Task
from app.domain.value_objects.field_role import FieldRole

PROJECT_FALLBACK_EMOJI = "📁"


class Common:
    """Тексты, общие для всех фич, и тексты доменных ошибок."""

    UNEXPECTED_ERROR = "Произошла непредвиденная ошибка. Попробуйте позже."

    UNKNOWN_COMMAND = "Команда не найдена"
    TOKEN_NOT_FOUND = "Notion-токен не найден. Откройте «Настройки» → Notion."
    CONFIG_NOT_FOUND = "Таблица Notion не настроена. Откройте «Настройки» → Notion."
    NOTION_AUTH_ERROR = (
        "Ошибка авторизации в Notion. Обновите токен в «Настройки» → Notion."
    )
    SETUP_INCOMPLETE = "Настройка Notion не завершена. Откройте «Настройки» → Notion."
    INVALID_NOTION_URL = (
        "Не удалось извлечь ID базы данных из ссылки. "
        "Отправьте корректную ссылку на таблицу Notion."
    )
    TABLE_NOT_SUITABLE = "Таблица не подходит для работы бота."

    @staticmethod
    def schema_changed(field_name: str, detail: str = "") -> str:
        message = (
            f"Структура таблицы изменилась: поле «{field_name}» "
            "не найдено или изменило тип."
        )
        if detail:
            message += f" {detail}"
        return message + " Обновите таблицу и поля в «Настройки» → Notion."


class Settings:
    TITLE = "Настройки"

    @staticmethod
    def page(*crumbs: str, body: str = "") -> str:
        path = " › ".join(html.escape(item) for item in (Settings.TITLE, *crumbs))
        header = f"<b>{Settings.TITLE}</b>\n<i>{path}</i>"
        return f"{header}\n\n{body}" if body else header


class NotionSetup:
    TITLE = "<b>Notion</b>"
    DISABLED_DESCRIPTION = (
        "Синхронизируйте задачи с вашим Notion. Это необязательно: "
        "бот продолжит работать и без него."
    )
    DISABLED_STATUS = "Функция выключена по умолчанию."
    ENABLED_STATUS = "Синхронизация включена."
    TOKEN_PROMPT = (
        "<b>Подключение Notion</b>\n\n"
        "Отправьте токен интеграции Notion следующим сообщением."
    )
    TOKEN_INVALID = "Токен не прошёл проверку. Проверьте его и отправьте новый."
    LINK_PROMPT = "Токен проверен. Теперь отправьте ссылку на таблицу Notion."
    TABLE_LINK_PROMPT = "Отправьте ссылку на новую таблицу Notion."
    ACTIVE_TOKEN_REQUIRED = (
        "Текущий токен больше не даёт доступа к Notion. "
        "Обновите токен и пройдите настройку заново."
    )
    SYNCING = "Синхронизирую с локальными задачами…"
    BACKFILLING = "Переношу существующие задачи в Notion…"
    SYNC_FAILED = "Не удалось синхронизировать задачи. Попробуйте позже."
    BUTTON_CONNECT = "Подключить"
    BUTTON_REPLACE_TOKEN = "Обновить токен"
    BUTTON_REPLACE_TABLE = "Изменить таблицу и поля"
    BUTTON_DISABLE = "Выключить"
    BUTTON_CANCEL = "Отмена"
    BUTTON_BACK = "Назад"
    BUTTON_BACKFILL_YES = "Перенести"
    BUTTON_BACKFILL_NO = "Не переносить"
    BUTTON_BACKFILL_RETRY = "Повторить импорт"
    BUTTON_CONFIRM_MAPPING = "Подтвердить и синхронизировать"
    BUTTON_RESTART_MAPPING = "Настроить поля заново"
    CALLBACK_START = "notion_setup:initial_connect"
    CALLBACK_REPLACE_TOKEN = "notion_setup:replace_token"
    CALLBACK_REPLACE_TABLE = "notion_setup:replace_table"
    CALLBACK_CANCEL = "notion_setup:cancel"
    CALLBACK_CONFIRM_MAPPING = "setup_mapping:confirm"
    CALLBACK_RESTART_MAPPING = "setup_mapping:restart"

    @staticmethod
    def mapping_confirmation(mappings: list[FieldMapping]) -> str:
        by_role = {mapping.role: mapping for mapping in mappings}
        labels = (
            (FieldRole.TITLE, "Название", False),
            (FieldRole.STATUS, "Статус", False),
            (FieldRole.DATE, "Дата", True),
            (FieldRole.PROJECT, "Проект", True),
            (FieldRole.DESCRIPTION, "Описание", True),
        )
        lines = ["<b>Проверьте настройки</b>", ""]
        for role, label, optional in labels:
            mapping = by_role.get(role)
            if mapping is None and optional:
                lines.append(f"{label}: Не подключено")
            elif mapping is not None:
                value = f"{mapping.field_name} ({mapping.field_type.value})"
                if role == FieldRole.STATUS and mapping.done_values:
                    value += f" — {', '.join(mapping.done_values)}"
                lines.append(f"{label}: {value}")
        return "\n".join(lines)

    @staticmethod
    def backfill_question(count: int) -> str:
        return (
            "<b>Настройка завершена.</b>\n\n"
            f"Перенести в Notion существующие задачи ({count})? "
            "Сопоставленные проекты будут перенесены вместе с задачами."
        )

    @staticmethod
    def backfill_done(imported: int) -> str:
        return f"Импорт завершён. Перенесено задач: {imported}."

    @staticmethod
    def backfill_partial(imported: int, failed: int) -> str:
        return (
            f"Перенесено задач: {imported}. Не удалось перенести: {failed}. "
            "Повторите импорт оставшихся задач."
        )

    @staticmethod
    def sync_done(count: int) -> str:
        return Sync.done(count)


class Start:
    WELCOME = (
        "<b>Assistant</b>\n\n"
        "Помогает быстро фиксировать и завершать задачи.\n\n"
        "/tasks — твои задачи\n"
        "/settings — настройки\n"
        "Просто напиши сообщение — оно станет задачей."
    )


class Tasks:
    EMPTY = (
        "Сейчас активных задач нет. Просто отправьте мне текст или голосовое "
        "сообщение — я помогу оформить его как новую задачу."
    )
    NOT_FOUND = "Задача не найдена."
    SEPARATOR = "— — — — — — — — — — — — — — — — — —"

    EDIT_PROMPT = "Отправьте новое название задачи:"
    TITLE_UPDATED = "✅ Название обновлено."
    DESCRIPTION_PROMPT = (
        "Отправьте описание задачи. Строки, начинающиеся с «- », станут подзадачами."
    )
    PROJECT_PROMPT = "Выберите проект для задачи:"
    DATE_PROMPT = "Выберите дату или отправьте её в формате ДД.ММ.ГГГГ:"
    DATE_INVALID = "Введите реальную дату в формате ДД.ММ.ГГГГ."
    AI_PREVIEW = "Проверьте предложенный текст:"
    AI_FAILED = "Не удалось подготовить текст. Попробуйте ещё раз."

    BUTTON_DONE = "✅"
    BUTTON_ACTIVE = "❎"
    BUTTON_EDIT = "#️⃣"
    BUTTON_CHANGE_PROJECT = "↪️"
    BUTTON_NO_PROJECT = "Без проекта"
    BUTTON_DESCRIPTION = "🔤"
    BUTTON_CLEAR_DESCRIPTION = "очистить описание"
    BUTTON_DUE_DATE = "*️⃣"
    BUTTON_SMART = "❇️"
    BUTTON_SIMPLE_STEPS = "🈯️"
    BUTTON_APPLY = "Применить"
    BUTTON_REPLACE = "Заменить"
    BUTTON_ADD = "Добавить"
    BUTTON_CANCEL = "Отмена"
    BUTTON_BACK = "назад"
    BUTTON_DELETE = "🚮"
    BUTTON_RECENT = "✅ Недавние"
    BUTTON_HIDE_RECENT = "▾ Скрыть недавние"

    RECENT_TITLE = "Недавние"
    RECENT_EMPTY = "Недавних выполненных задач нет."

    TOAST_DONE = "Готово"
    TOAST_ACTIVE = "Активно"
    TOAST_DELETED = "Удалено"
    TOAST_DESCRIPTION_CLEARED = "Описание очищено"

    @staticmethod
    def voice_description_preview(transcript: str) -> str:
        return f"Распознано:\n\n«{html.escape(transcript)}»"

    @staticmethod
    def project_empty(project_name: str) -> str:
        return f"В проекте «{html.escape(project_name)}» пока нет активных задач."

    @staticmethod
    def project_view(project_name: str, emoji: str | None, tasks: list[Task]) -> str:
        lines = [
            f"{emoji or PROJECT_FALLBACK_EMOJI} <b>{html.escape(project_name)}</b>",
            Tasks.SEPARATOR,
            "",
        ]
        for index, task in enumerate(tasks, start=1):
            suffix = f" ({_format_day_month(task.due_date)})" if task.due_date else ""
            lines.append(f"- {html.escape(task.title)}{suffix} *{index}")
        return "\n".join(lines)

    @staticmethod
    def task_details(
        project_name: str, emoji: str | None, task: Task, number: int
    ) -> str:
        lines = [
            f"{emoji or PROJECT_FALLBACK_EMOJI} <b>{html.escape(project_name)}</b>",
            "",
            f"<b>*{number}</b> {html.escape(task.title)}",
        ]
        if task.due_date:
            lines.append(f"Дедлайн: {_format_day_month(task.due_date)}")
        return "\n".join(lines)

    @staticmethod
    def first_step(step_text: str) -> str:
        return f"→ Первый шаг: <i>{html.escape(step_text)}</i>"


class Projects:
    TITLE = "<b>Проекты</b>"
    EMPTY = "Проектов пока нет. Добавьте первый, чтобы группировать задачи."
    ARCHIVE_EMPTY = "Архивных проектов пока нет."
    ASK_NAME = "Отправьте название нового проекта:"
    ASK_RENAME = "Отправьте новое название проекта:"
    ASK_EMOJI = "Отправьте один emoji для проекта:"
    BUTTON_MANAGE = "Управлять проектами"
    BUTTON_ADD = "Добавить проект"
    BUTTON_RENAME = "Переименовать"
    BUTTON_EMOJI = "Изменить emoji"
    BUTTON_ARCHIVE = "Архивировать"
    BUTTON_RESTORE = "Восстановить"
    BUTTON_DELETE = "Удалить"
    BUTTON_ARCHIVE_LIST = "Архив"
    BUTTON_MAPPING = "Настроить Notion"
    BUTTON_BACK = "Назад"
    BUTTON_CONFIRM_DELETE = "Удалить навсегда"

    @staticmethod
    def deleted(task_count: int) -> str:
        return f"Проект удалён. С проекта снято задач: {task_count}."

    @staticmethod
    def mapping_apply_question(task_count: int) -> str:
        return (
            f"Применить новый мапинг к уже синхронизированным задачам ({task_count})?"
        )


class Plan:
    PROCESSING = "Обрабатываю план..."
    KEPT = "Оставил текущий план."
    DRAFT_EMPTY = "Добавьте хотя бы одну задачу и отредактируйте сообщение ещё раз."
    DRAFT_STALE = "Этот предпросмотр устарел. Проверьте обновлённый план."

    PROMPT_TITLE = "Планирование · текущие задачи"
    PROMPT_EMPTY = "Активных задач пока нет. План всё равно можно составить."
    PROMPT_INSTRUCTION = (
        "Отправьте план дня обычным текстом — я распознаю блоки, задачи и "
        "покажу результат перед сохранением."
    )
    HELP_TITLE = "Как составить план"
    HELP_STEPS = (
        "Назовите блок дня, например: «Утро 09:00».",
        "Обычная задача начинается с «-», а подзадача — с «—».",
        "Задача с чекбоксом начинается с «@».",
        "Отправьте план: я свяжу знакомые задачи и покажу результат перед сохранением.",
    )
    HELP_EXAMPLE = (
        "Утро 09:00\n"
        "- Завтрак\n"
        "— Сделать кофе\n"
        "@ Позвонить клиенту\n\n"
        "Рабочая сессия 11:00\n"
        "- Подготовить рекламу"
    )
    REVIEW_TITLE = "🌤 План обработан"
    REVIEW_HINT = "Чтобы внести правки, отредактируйте своё сообщение с планом."
    EMPTY_DAY = "На сегодня пока нет плана. Соберём его?"
    EXISTING_PLAN_INTRO = "На завтра уже есть план:"
    EXISTING_PLAN_QUESTION = "Пересоздать план?"

    BUTTON_RECREATE = "Пересоздать"
    BUTTON_KEEP = "Оставить"
    BUTTON_HELP = "Как это работает"
    BUTTON_HIDE_HELP = "Скрыть инструкцию"
    BUTTON_CANCEL = "🧯 Отмена"
    BUTTON_CONFIRM = "✈️ Поехали"
    BUTTON_CREATE_TODAY = "Собрать план"

    TOAST_MARKED = "✓ Отмечено"
    TOAST_UNMARKED = "Снято"
    ITEM_NOT_FOUND = "Пункт плана устарел или недоступен."

    _TASK_LIST_LIMIT = 20
    _EXAMPLE = (
        "Напиши план на завтра в свободной форме.\n"
        "Пример:\n"
        "Утро 9:00\n"
        "- Завтрак\n"
        "- Чтение\n\n"
        "Сессия 1 11-13\n"
        "- Финансовый бот\n"
        "- Запустить экземпляр"
    )
    _NO_TASKS = (
        "У тебя пока нет активных задач.\n\n"
        "Напиши план на завтра в свободной форме:"
    )

    @staticmethod
    def input_prompt(tasks: list[Task]) -> str:
        if not tasks:
            return Plan._NO_TASKS

        lines = ["<b>Твои активные задачи:</b>", ""]
        for task in tasks[: Plan._TASK_LIST_LIMIT]:
            prefix = f"[{task.project_name}] " if task.project_name else ""
            lines.append(f"• {html.escape(prefix + task.title)}")
        if len(tasks) > Plan._TASK_LIST_LIMIT:
            lines.append(f"... и ещё {len(tasks) - Plan._TASK_LIST_LIMIT}")
        lines.extend(["", Plan._EXAMPLE])
        return "\n".join(lines)

    @staticmethod
    def plan_view(plan: DayPlan) -> str:
        lines = [f"<b>{html.escape(plan.day_label)}</b>"]
        for block in plan.blocks:
            header = f"\n■ {html.escape(block.name)}"
            if block.time_label:
                header += f" {html.escape(block.time_label)}"
            lines.append(header)
            for item in block.items:
                marker = "✓ " if item.is_completed else "- "
                lines.append(f"{marker}{html.escape(item.text)}")
        return "\n".join(lines)

    @staticmethod
    def existing_plan(plan: DayPlan) -> str:
        return (
            "На завтра уже есть план:\n\n"
            f"{Plan.plan_view(plan)}\n\n"
            "Пересоздать план?"
        )

    @staticmethod
    def item_button(text: str, is_completed: bool) -> str:
        limit = 64
        label = f"{'✓' if is_completed else '☐'} {text}"
        if len(label) <= limit:
            return label
        return label[: limit - 3].rstrip() + "..."


class Habits:
    DASHBOARD_EMPTY = (
        "<b>ПРИВЫЧКИ</b>\n\n"
        "Привычки ещё не настроены. Добавь первую привычку в настройках."
    )
    SETTINGS_HEADER = "<b>Настройки привычек</b>"
    NO_HABITS = "Активных привычек пока нет."
    NOTHING_TO_ARCHIVE = "Нет активных привычек для архивации."
    ARCHIVE_PROMPT = "Какую привычку архивировать?"
    ACTION_FAILED = "Не удалось обработать действие."

    ASK_NAME = "Как называется привычка?"
    ASK_TRACKING_TYPE = "Что будем трекать?"
    ASK_UNIT = (
        "Какая основная единица измерения?\n\n"
        "Можно отправить текстом или пропустить."
    )
    ASK_GOAL_TYPE = "Какая регулярность?"
    ASK_GOAL_TARGET = "Сколько раз?"
    ASK_GOAL_TARGET_CUSTOM = "Отправь число."
    ASK_QUICK_VALUES = (
        "Какие быстрые значения добавить?\n\n"
        "Например: 10/20/30, или пропусти — возьмём 5/10/20."
    )
    QUICK_VALUES_INVALID = (
        "Отправь значения через /, запятую или пробел. Например: 10/20/30"
    )
    TRACKING_TYPE_INVALID = "Выбери тип трекинга кнопкой ниже."
    GOAL_TYPE_INVALID = "Выбери регулярность кнопкой ниже."

    BUTTON_ADD = "Добавить привычку"
    BUTTON_ARCHIVE = "Архивировать"
    BUTTON_SKIP = "Пропустить"
    BUTTON_OTHER = "Другое"
    BUTTON_BACK = "Назад"
    BUTTON_DONE = "Готово"
    BUTTON_MANAGE = "Управлять привычками"
    BUTTON_ENABLE = "Включить"
    BUTTON_DISABLE = "Выключить"
    BUTTON_EDIT = "Редактировать"

    TOAST_MARKED = "✓ Отмечено"
    TOAST_UNMARKED = "Снято"
    TOAST_SAVED = "✓ Сохранено"
    TOAST_ARCHIVED = "Архивировано"
    TOAST_REFRESHED = "Обновлено"

    @staticmethod
    def creation_prompt(question: str, summary: str) -> str:
        lines = ["<b>Настройка привычки:</b>"]
        if summary:
            lines.append(summary)
        lines.extend(["", "❓<b>Вопрос:</b>", html.escape(question)])
        return "\n".join(lines)

    @staticmethod
    def settings(habits: list[tuple[str | None, str]]) -> str:
        lines = [Habits.SETTINGS_HEADER, ""]
        if not habits:
            lines.append(Habits.NO_HABITS)
            return "\n".join(lines)
        for emoji, name in habits:
            prefix = f"{emoji} " if emoji else ""
            lines.append(f"{prefix}{html.escape(name)}")
        return "\n".join(lines)

    @staticmethod
    def management_list(habits) -> str:
        if not habits:
            return "<b>Привычки</b>\n\nПривычек пока нет."
        lines = ["<b>Привычки</b>", ""]
        for habit in habits:
            status = "включена" if habit.status == "active" else "выключена"
            lines.append(f"{habit.emoji + ' ' if habit.emoji else ''}{html.escape(habit.name)} — {status}")
        return "\n".join(lines)

    @staticmethod
    def created(name: str) -> str:
        return f"Привычка «{html.escape(name)}» создана."


class Capture:
    CANCELLED = "Отменено."
    VOICE_RETRY = (
        "Не удалось распознать голосовое сообщение. "
        "Попробуйте записать его ещё раз или напишите задачу текстом."
    )

    BUTTON_ADD = "Добавить"
    BUTTON_ADD_AS_IS = "Добавить как есть"
    BUTTON_CLARIFY = "Уточнить"
    BUTTON_CANCEL = "Отмена"

    @staticmethod
    def preview(text: str, project: str | None, problem: str | None) -> str:
        lines = ["Добавить задачу?", "", f"«{html.escape(text)}»"]
        if project:
            lines.append(f"Проект: {html.escape(project)}")
        if problem:
            lines.extend(["", f"⚠️ {html.escape(problem)}"])
        return "\n".join(lines)

    @staticmethod
    def question(text: str) -> str:
        return f"❓ {html.escape(text)}"

    @staticmethod
    def confirm(title: str) -> str:
        return f"Создать задачу?\n\n«{html.escape(title)}»"

    @staticmethod
    def added_with_title(title: str) -> str:
        return f"〽️ {html.escape(title)}"


class Inbox:
    CAPTURED = "Сохранено для разбора."
    VOICE_RETRY = (
        "Не удалось распознать голосовое сообщение. "
        "Попробуйте записать его ещё раз или отправьте мысль текстом."
    )
    IMAGE_RETRY = "Не удалось сохранить изображение. Попробуйте отправить его ещё раз."
    DISABLED = "Сначала включите «Разбор входящих» в /settings."
    EMPTY = "Входящих для разбора пока нет."
    STALE_ACTION = "Действие устарело. Откройте следующий элемент заново."
    HELP = (
        "Включите «Разбор входящих» в /settings, затем отправляйте боту текст, "
        "голос или фотографию. Всё попадёт во «Входящие» без создания задачи.\n\n"
        "Откройте /inbox, чтобы разобрать записи по одной:\n"
        "✅ задача · 📝 локальная заметка · ⏲️ напоминание\n"
        "🗑️ удалить · ↪️ отложить · ⏹️ закончить разбор\n\n"
        "Для голоса сохраняется только распознанный текст; фотография хранится "
        "без анализа. Заметки остаются в локальной базе; отдельную базу Notion "
        "можно подключить в карточке функции."
    )


class Sync:
    STARTED = "Синхронизирую с локальными задачами..."
    FAILED = (
        "Настройка сохранена, но синхронизировать сейчас не получилось. "
        "Попробую позже автоматически."
    )
    MENU = "Выберите, как синхронизировать задачи с Notion:"
    CANCELLED = "Синхронизация отменена."
    PREVIEW_CHANGED = "Изменения обновились. Проверьте последствия и подтвердите ещё раз."
    BUTTON_NORMAL = "Обычная"
    BUTTON_NOTION = "Notion — источник истины"
    BUTTON_TELEGRAM = "Telegram — источник истины"
    BUTTON_CONFIRM = "Подтвердить синхронизацию"
    BUTTON_CANCEL = "Отмена"

    @staticmethod
    def preview(mode: str, create_count: int, update_count: int, archive_count: int) -> str:
        source = "Notion" if mode == "notion" else "Telegram"
        return (
            f"{source} станет источником истины для задач.\n\n"
            f"Будет создано: {create_count}\n"
            f"Будет обновлено: {update_count}\n"
            f"Будет архивировано: {archive_count}\n\n"
            "Продолжить?"
        )

    @staticmethod
    def manual_done(create_count: int, update_count: int, archive_count: int) -> str:
        return (
            "Синхронизация завершена.\n\n"
            f"Создано: {create_count}\n"
            f"Обновлено: {update_count}\n"
            f"Архивировано: {archive_count}"
        )

    @staticmethod
    def done(count: int) -> str:
        # В русском склоняется и глагол, и существительное: «синхронизирована
        # 1 задача», но «синхронизировано 2 задачи» и «...12 задач».
        is_singular = count % 10 == 1 and count % 100 != 11
        verb = "синхронизирована" if is_singular else "синхронизировано"
        return f"Готово: {verb} {count} {_tasks_word(count)}."


def _tasks_word(count: int) -> str:
    if count % 100 in {11, 12, 13, 14}:
        return "задач"
    remainder = count % 10
    if remainder == 1:
        return "задача"
    if remainder in {2, 3, 4}:
        return "задачи"
    return "задач"


def _format_day_month(value: date) -> str:
    return value.strftime("%d.%m")
