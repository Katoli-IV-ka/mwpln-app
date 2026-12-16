"""Convert domain data to Telegram Rich Message block dictionaries.

The functions in this module intentionally do not send messages or inspect
feature flags. They only turn already-selected domain data into the structured
``InputRichMessage.blocks`` representation accepted by Telegram.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.domain.entities.day_plan import DayPlan, PlanItem
from app.domain.entities.habit import Habit
from app.domain.entities.plan_draft import PlanDraft
from app.domain.entities.task import Task
from app.messages import Plan as PlanMessages

RichBlock = dict[str, Any]
RICH_MESSAGE_MAX_BLOCKS = 500
RICH_MESSAGE_MAX_TEXT_BYTES = 32_768

_TASKS_TRUNCATION_NOTICE = (
    "Показана часть списка задач: остальное скрыто из-за лимита Telegram."
)
_PLAN_TRUNCATION_NOTICE = (
    "Показана часть плана: остальное скрыто из-за лимита Telegram."
)


@dataclass(frozen=True)
class RichMessagePresentation:
    """A bounded payload and the domain items that remain visible in it."""

    blocks: list[RichBlock]
    visible_item_ids: frozenset[int]
    is_truncated: bool


@dataclass(frozen=True)
class _RichUnit:
    block: RichBlock
    item_id: int | None = None


def render_tasks(
    tasks: list[Task], title: str, *, start_number: int = 1
) -> list[RichBlock]:
    """Render a numbered task list without performing any transport work."""
    return render_tasks_presentation(tasks, title, start_number=start_number).blocks


def render_tasks_presentation(
    tasks: list[Task], title: str, *, start_number: int = 1,
    empty_text: str | None = None,
) -> RichMessagePresentation:
    """Render a task list within Telegram's Rich Message display limits."""
    units = [_RichUnit(_heading(title, size=2))]
    if not tasks and empty_text:
        units.append(_empty_task_unit(empty_text))
    units.extend(_task_units(tasks, start_number=start_number))
    return _limit_units(units, _TASKS_TRUNCATION_NOTICE)


def render_task_sections_presentation(
    tasks: list[Task],
    title: str,
    *,
    recent_tasks: list[Task] | None = None,
    empty_text: str | None = None,
    recent_title: str = "Недавние",
    recent_empty_text: str | None = None,
) -> RichMessagePresentation:
    """Render active and optionally recent tasks within one message limit."""
    units = [_RichUnit(_heading(title, size=2))]
    if not tasks and empty_text:
        units.append(_empty_task_unit(empty_text))
    units.extend(_task_units(tasks, start_number=1))
    if recent_tasks is not None:
        units.append(_RichUnit(_heading(recent_title, size=3)))
        if not recent_tasks and recent_empty_text:
            units.append(_RichUnit(_paragraph(recent_empty_text)))
        units.extend(_task_units(recent_tasks, start_number=len(tasks) + 1))
    return _limit_units(units, _TASKS_TRUNCATION_NOTICE)


def _empty_task_unit(text: str) -> _RichUnit:
    return _RichUnit(
        {
            "type": "details",
            "summary": text,
            "blocks": _details_blocks([]),
        }
    )


def _task_units(tasks: list[Task], *, start_number: int) -> list[_RichUnit]:
    return [
        _RichUnit(
            {
                "type": "details",
                "summary": f"{number}. {task.title}",
                "blocks": _details_blocks(_task_details(task)),
            },
            task.id,
        )
        for number, task in enumerate(tasks, start=start_number)
    ]


def render_plan(plan: DayPlan, habits: list[Habit]) -> list[RichBlock]:
    """Render a day plan, preserving item text and stable main-item numbers."""
    return render_plan_presentation(plan, habits).blocks


def render_plan_presentation(
    plan: DayPlan, habits: list[Habit]
) -> RichMessagePresentation:
    """Render a day plan and identify the plan-item controls safe to show."""
    units = [_RichUnit(_heading(_plan_title(plan.day_label, plan.plan_date), size=2))]
    if habits:
        units.append(_RichUnit(_habit_list(habits)))

    for block in plan.blocks:
        # Separate the title (and every following section) from a day block.
        # A non-breaking space keeps the blank paragraph visible to Telegram.
        units.append(_RichUnit(_paragraph("\u00a0")))
        units.append(_RichUnit(_block_heading(block)))
        for item in block.items:
            units.append(_RichUnit(_plan_item_block(item), item.id))
    return _limit_units(units, _PLAN_TRUNCATION_NOTICE)


def render_plan_prompt(
    tasks: list[Task], *, show_help: bool, title: str = PlanMessages.PROMPT_TITLE,
    instruction: str | None = PlanMessages.PROMPT_INSTRUCTION,
    empty_text: str | None = None,
) -> list[RichBlock]:
    """Render the /plan task reference with the optional usage guide."""
    if tasks:
        blocks = render_tasks(tasks, title)
    else:
        blocks = [_heading(title, size=2), _paragraph(empty_text or PlanMessages.PROMPT_EMPTY)]

    if instruction:
        blocks.extend([_paragraph("\u00a0"), _paragraph(instruction)])

    if not show_help:
        return blocks

    blocks.extend(
        [
            _heading(PlanMessages.HELP_TITLE, size=3),
            {
                "type": "list",
                "items": [
                    {"blocks": [_paragraph(step)]}
                    for step in PlanMessages.HELP_STEPS
                ],
            },
            {
                "type": "blockquote",
                "blocks": [_paragraph(PlanMessages.HELP_EXAMPLE)],
            },
        ]
    )
    return blocks


def render_plan_review(draft: PlanDraft) -> list[RichBlock]:
    """Render the reply shown while a submitted plan awaits confirmation."""
    names = [_block_label(block.name, block.time_label) for block in draft.blocks]
    visible_names = " / ".join(names[:4])
    if len(names) > 4:
        visible_names += " / …"
    linked_count = sum(
        item.task_id is not None for block in draft.blocks for item in block.items
    )
    item_count = sum(len(block.items) for block in draft.blocks)
    blocks: list[RichBlock] = [
        _paragraph(PlanMessages.REVIEW_TITLE),
        _paragraph("Распознано:"),
        {
            "type": "list",
            "items": [
                {
                    "blocks": [
                        _paragraph(
                            f"блоки дня: {len(draft.blocks)}"
                            + (f" ({visible_names})" if visible_names else "")
                        )
                    ]
                },
                {"blocks": [_paragraph(f"связанные задачи: {linked_count}")]},
                {"blocks": [_paragraph(f"всего задач: {item_count}")]},
            ],
        },
    ]
    if draft.validation_error:
        blocks.append(_paragraph(draft.validation_error))
    else:
        blocks.append(_paragraph(PlanMessages.REVIEW_HINT))
    return blocks


def render_existing_plan_preview(plan: DayPlan) -> list[RichBlock]:
    """Render an existing plan as a plain, non-interactive quote."""
    lines = [plan.day_label.upper()]
    for block in plan.blocks:
        lines.extend(["", f"▪ {_block_label(block.name, block.time_label)}"])
        lines.extend(f"- {item.text}" for item in block.items)
    return [
        _paragraph(PlanMessages.EXISTING_PLAN_INTRO),
        {"type": "blockquote", "blocks": [_paragraph("\n".join(lines))]},
        _paragraph(PlanMessages.EXISTING_PLAN_QUESTION),
    ]


def render_empty_day_prompt() -> list[RichBlock]:
    """Render the /day empty state."""
    return [_paragraph(PlanMessages.EMPTY_DAY)]


def count_rich_blocks(blocks: list[RichBlock]) -> int:
    """Count top-level, details, list-item, and nested blocks emitted here."""
    total = 0
    for block in blocks:
        total += 1
        nested = block.get("blocks")
        if isinstance(nested, list):
            total += count_rich_blocks(nested)
        items = block.get("items")
        if isinstance(items, list):
            for item in items:
                total += 1
                item_blocks = item.get("blocks") if isinstance(item, dict) else None
                if isinstance(item_blocks, list):
                    total += count_rich_blocks(item_blocks)
    return total


def rich_message_text_bytes(blocks: list[RichBlock]) -> int:
    """Return the UTF-8 byte length of all user-visible rich text."""
    total = 0
    for block in blocks:
        for field in ("text", "summary", "credit", "caption", "expression"):
            if field in block:
                total += _rich_text_bytes(block[field])
        nested = block.get("blocks")
        if isinstance(nested, list):
            total += rich_message_text_bytes(nested)
        items = block.get("items")
        if isinstance(items, list):
            for item in items:
                item_blocks = item.get("blocks") if isinstance(item, dict) else None
                if isinstance(item_blocks, list):
                    total += rich_message_text_bytes(item_blocks)
    return total


def _limit_units(
    units: list[_RichUnit], truncation_notice: str
) -> RichMessagePresentation:
    full_blocks = [unit.block for unit in units]
    if _within_limits(full_blocks):
        return RichMessagePresentation(
            blocks=full_blocks,
            visible_item_ids=_visible_ids(units),
            is_truncated=False,
        )

    notice = _paragraph(truncation_notice)
    remaining_blocks = RICH_MESSAGE_MAX_BLOCKS - count_rich_blocks([notice])
    remaining_bytes = RICH_MESSAGE_MAX_TEXT_BYTES - rich_message_text_bytes([notice])
    blocks: list[RichBlock] = []
    visible_ids: set[int] = set()

    for unit in units:
        fitted, was_truncated = _fit_block(
            unit.block,
            max_blocks=remaining_blocks,
            max_text_bytes=remaining_bytes,
        )
        if fitted is None:
            break
        blocks.append(fitted)
        used_blocks = count_rich_blocks([fitted])
        used_bytes = rich_message_text_bytes([fitted])
        remaining_blocks -= used_blocks
        remaining_bytes -= used_bytes
        if unit.item_id is not None:
            visible_ids.add(unit.item_id)
        if was_truncated:
            break

    blocks.append(notice)
    return RichMessagePresentation(
        blocks=blocks,
        visible_item_ids=frozenset(visible_ids),
        is_truncated=True,
    )


def _fit_block(
    block: RichBlock, *, max_blocks: int, max_text_bytes: int
) -> tuple[RichBlock | None, bool]:
    if max_blocks < 1 or max_text_bytes < 0:
        return None, True

    block_type = block.get("type")
    if block_type == "details":
        return _fit_details_block(
            block, max_blocks=max_blocks, max_text_bytes=max_text_bytes
        )
    if block_type == "blockquote":
        return _fit_container_block(
            block, max_blocks=max_blocks, max_text_bytes=max_text_bytes
        )
    if block_type == "list":
        return _fit_list_block(
            block, max_blocks=max_blocks, max_text_bytes=max_text_bytes
        )

    result = dict(block)
    was_truncated = False
    for field in ("text", "summary", "credit", "caption", "expression"):
        if field not in result:
            continue
        fitted, field_truncated = _fit_rich_text(result[field], max_text_bytes)
        if _rich_text_bytes(result[field]) > 0 and _rich_text_bytes(fitted) == 0:
            return None, True
        result[field] = fitted
        max_text_bytes -= _rich_text_bytes(fitted)
        was_truncated = was_truncated or field_truncated
    return result, was_truncated


def _fit_details_block(
    block: RichBlock, *, max_blocks: int, max_text_bytes: int
) -> tuple[RichBlock | None, bool]:
    if max_blocks < 2:
        return None, True

    # Telegram requires at least one child in a details block. Reserve a
    # visually blank child before fitting the summary so a long task title can
    # never turn an otherwise expandable task into a paragraph.
    fallback_child = _paragraph("\u00a0")
    fallback_bytes = rich_message_text_bytes([fallback_child])
    summary, summary_truncated = _fit_rich_text(
        block["summary"], max_text_bytes - fallback_bytes
    )
    summary_bytes = _rich_text_bytes(summary)
    if _rich_text_bytes(block["summary"]) > 0 and summary_bytes == 0:
        return None, True

    remaining_blocks = max_blocks - 1
    remaining_bytes = max_text_bytes - summary_bytes
    fitted_nested: list[RichBlock] = []
    nested_blocks = block.get("blocks", [])
    nested_truncated = False
    for nested in nested_blocks:
        fitted, was_truncated = _fit_block(
            nested,
            max_blocks=remaining_blocks,
            max_text_bytes=remaining_bytes,
        )
        if fitted is None:
            nested_truncated = True
            break
        fitted_nested.append(fitted)
        remaining_blocks -= count_rich_blocks([fitted])
        remaining_bytes -= rich_message_text_bytes([fitted])
        if was_truncated:
            nested_truncated = True
            break

    if len(fitted_nested) != len(nested_blocks):
        nested_truncated = True
    if not fitted_nested and nested_blocks:
        result = dict(block)
        result["summary"] = summary
        result["blocks"] = [fallback_child]
        return result, True

    result = dict(block)
    result["summary"] = summary
    result["blocks"] = fitted_nested
    return result, summary_truncated or nested_truncated


def _fit_container_block(
    block: RichBlock, *, max_blocks: int, max_text_bytes: int
) -> tuple[RichBlock | None, bool]:
    """Fit a blockquote-like block whose content is nested rich blocks."""
    remaining_blocks = max_blocks - 1
    remaining_bytes = max_text_bytes
    fitted_nested: list[RichBlock] = []
    nested_blocks = block.get("blocks", [])
    was_truncated = False

    for nested in nested_blocks:
        fitted, nested_truncated = _fit_block(
            nested,
            max_blocks=remaining_blocks,
            max_text_bytes=remaining_bytes,
        )
        if fitted is None:
            was_truncated = True
            break
        fitted_nested.append(fitted)
        remaining_blocks -= count_rich_blocks([fitted])
        remaining_bytes -= rich_message_text_bytes([fitted])
        if nested_truncated:
            was_truncated = True
            break

    if len(fitted_nested) != len(nested_blocks):
        was_truncated = True
    if not fitted_nested and nested_blocks:
        return None, True

    result = dict(block)
    result["blocks"] = fitted_nested
    return result, was_truncated


def _fit_list_block(
    block: RichBlock, *, max_blocks: int, max_text_bytes: int
) -> tuple[RichBlock | None, bool]:
    remaining_blocks = max_blocks - 1
    remaining_bytes = max_text_bytes
    fitted_items: list[dict[str, Any]] = []
    items = block.get("items", [])
    was_truncated = False

    for item in items:
        if remaining_blocks < 2:
            was_truncated = True
            break
        fitted_blocks: list[RichBlock] = []
        item_blocks = item.get("blocks", [])
        item_block_budget = remaining_blocks - 1
        for nested in item_blocks:
            fitted, nested_truncated = _fit_block(
                nested,
                max_blocks=item_block_budget,
                max_text_bytes=remaining_bytes,
            )
            if fitted is None:
                was_truncated = True
                break
            fitted_blocks.append(fitted)
            used_blocks = count_rich_blocks([fitted])
            used_bytes = rich_message_text_bytes([fitted])
            item_block_budget -= used_blocks
            remaining_bytes -= used_bytes
            if nested_truncated:
                was_truncated = True
                break
        if not fitted_blocks:
            was_truncated = True
            break

        fitted_item = dict(item)
        fitted_item["blocks"] = fitted_blocks
        fitted_items.append(fitted_item)
        remaining_blocks -= 1 + count_rich_blocks(fitted_blocks)
        if was_truncated:
            break

    if len(fitted_items) != len(items):
        was_truncated = True
    if not fitted_items:
        return None, True

    result = dict(block)
    result["items"] = fitted_items
    return result, was_truncated


def _fit_rich_text(value: Any, max_bytes: int) -> tuple[Any, bool]:
    if isinstance(value, str):
        return _truncate_utf8(value, max_bytes)
    if isinstance(value, list):
        fitted_values: list[Any] = []
        remaining = max_bytes
        was_truncated = False
        for part in value:
            fitted, part_truncated = _fit_rich_text(part, remaining)
            fitted_values.append(fitted)
            remaining -= _rich_text_bytes(fitted)
            was_truncated = was_truncated or part_truncated
            if part_truncated:
                break
        if len(fitted_values) != len(value):
            was_truncated = True
        return fitted_values, was_truncated
    if isinstance(value, dict):
        result = dict(value)
        if "text" not in result:
            return result, False
        result["text"], was_truncated = _fit_rich_text(result["text"], max_bytes)
        return result, was_truncated
    return value, False


def _truncate_utf8(value: str, max_bytes: int) -> tuple[str, bool]:
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value, False
    if max_bytes <= 0:
        return "", True

    ellipsis = "…"
    ellipsis_bytes = ellipsis.encode("utf-8")
    if max_bytes < len(ellipsis_bytes):
        return encoded[:max_bytes].decode("utf-8", errors="ignore"), True

    prefix = encoded[: max_bytes - len(ellipsis_bytes)].decode("utf-8", errors="ignore")
    return f"{prefix}{ellipsis}", True


def _rich_text_bytes(value: Any) -> int:
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    if isinstance(value, list):
        return sum(_rich_text_bytes(part) for part in value)
    if isinstance(value, dict) and "text" in value:
        return _rich_text_bytes(value["text"])
    return 0


def _visible_ids(units: list[_RichUnit]) -> frozenset[int]:
    return frozenset(unit.item_id for unit in units if unit.item_id is not None)


def _within_limits(blocks: list[RichBlock]) -> bool:
    return (
        count_rich_blocks(blocks) <= RICH_MESSAGE_MAX_BLOCKS
        and rich_message_text_bytes(blocks) <= RICH_MESSAGE_MAX_TEXT_BYTES
    )


def _plan_item_block(item: PlanItem) -> RichBlock:
    rendered_text: str | dict[str, str] = item.text
    if item.kind != "checkbox" and item.is_completed:
        rendered_text = {"type": "strikethrough", "text": item.text}

    if item.kind != "checkbox":
        summary: str | dict[str, str]
        if isinstance(rendered_text, dict):
            summary = {
                "type": "strikethrough",
                "text": _numbered_item_text(item.number, item.text),
            }
        else:
            summary = _numbered_item_text(item.number, item.text)
        return {
            "type": "details",
            "summary": summary,
            "blocks": _details_blocks(
                [_paragraph(f"— {sub_item}") for sub_item in item.sub_items]
            ),
        }

    entry: dict[str, Any] = {
        "blocks": [_paragraph(_numbered_item_text(item.number, item.text))],
        "type": "1",
    }
    if item.kind == "checkbox":
        entry.update(has_checkbox=True, is_checked=item.is_completed)
    return {"type": "list", "items": [entry]}


def _numbered_item_text(number: int | None, text: str) -> str:
    return f"{number}. {text}" if number is not None else text


def _details_blocks(blocks: list[RichBlock]) -> list[RichBlock]:
    """Telegram requires an expandable details block to contain a child block."""
    return blocks or [_paragraph("\u00a0")]


def _block_heading(block: Any) -> RichBlock:
    return {
        "type": "blockquote",
        "blocks": [_heading(f"▫️ {_block_label(block.name, block.time_label)}", size=5)],
    }


def _block_label(name: str, time_label: str | None) -> str:
    return f"{name} {time_label}" if time_label else name


def _task_details(task: Task) -> list[RichBlock]:
    details: list[RichBlock] = []
    if task.project_name:
        prefix = f"{task.project_emoji} " if task.project_emoji else ""
        details.append(_paragraph(f"Проект: {prefix}{task.project_name}"))
    if task.due_date:
        details.append(_paragraph(f"Дедлайн: {_format_day_month(task.due_date)}"))
    details.extend(_description_blocks(task.description))

    # ``Task`` has no native sub-items today, but the renderer deliberately
    # supports enriched task projections without coupling the domain entity to
    # the presentation model.
    sub_items = getattr(task, "sub_items", ())
    details.extend(_paragraph(f"— {sub_item}") for sub_item in sub_items)
    return details


def _description_blocks(description: str | None) -> list[RichBlock]:
    """Render stored description text and its ``- `` lines as subtasks.

    The source remains raw text so the same value can be sent unchanged to
    Notion. Only the Telegram presentation interprets a line that begins with
    ``- `` as a visual subtask.
    """
    if not description:
        return []

    blocks: list[RichBlock] = []
    text_lines: list[str] = []

    def flush_text() -> None:
        if text_lines:
            text = "\n".join(text_lines)
            if text:
                blocks.append(_paragraph(text))
            text_lines.clear()

    for line in description.splitlines():
        if line.startswith("- "):
            flush_text()
            blocks.append(_paragraph(f"— {line[2:]}"))
        else:
            text_lines.append(line)
    flush_text()
    return blocks


def _habit_list(habits: list[Habit]) -> RichBlock:
    return {
        "type": "list",
        "items": [{"blocks": [_paragraph(_habit_text(habit))]} for habit in habits],
    }


def _habit_text(habit: Habit) -> str | dict[str, str]:
    label = f"{habit.emoji} {habit.name}" if habit.emoji else habit.name
    if _habit_is_completed(habit):
        return {"type": "strikethrough", "text": label}
    return label


def _habit_is_completed(habit: Habit) -> bool:
    return habit.is_completed


def _heading(text: str, *, size: int) -> RichBlock:
    return {"type": "heading", "text": text, "size": size}


def _paragraph(text: str | dict[str, str]) -> RichBlock:
    return {"type": "paragraph", "text": text}


def _plan_title(day_label: str, plan_date: date) -> str:
    return f"{day_label} · {_format_day_month(plan_date)}"


def _format_day_month(value: date) -> str:
    return value.strftime("%d.%m")
