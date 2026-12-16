from __future__ import annotations

import json

from app.domain.services.plan_parser import ParsedItem

_SYSTEM = (
    "You match a user's already-parsed plan actions to existing tasks. "
    "Respond only with valid JSON."
)

_PROMPT = """\
Match only the numbered parsed actions below to the available tasks.

NUMBERED PARSED ACTIONS:
{items}

AVAILABLE TASKS:
{tasks}

Return ONLY valid JSON with this exact schema:
{{
  "matches": [
    {{"number": <int>, "task_id": <int|null>}}
  ]
}}

Rules:
- Use only a number from NUMBERED PARSED ACTIONS.
- Use only an id from AVAILABLE TASKS, or null when there is no confident match.
- Match by semantic similarity of task title and project name.
- Do not add, remove, rewrite, or infer any plan structure, action text, headings, or sub-items.
"""


class PlanProcessor:
    def __init__(self, llm_client) -> None:
        self._llm = llm_client

    async def match_task_ids(
        self, items: list[ParsedItem], tasks: list[dict]
    ) -> dict[int, int | None]:
        numbered_items = [
            {"number": item.number, "text": item.text}
            for item in items
            if item.number is not None
        ]
        if not numbered_items:
            return {}

        prompt = _PROMPT.format(
            items=json.dumps(numbered_items, ensure_ascii=False, indent=2),
            tasks=json.dumps(tasks, ensure_ascii=False, indent=2),
        )
        response = await self._llm.complete(prompt, system=_SYSTEM)
        return self._parse_matches(response, numbered_items, tasks)

    def _parse_matches(
        self,
        raw: str,
        numbered_items: list[dict],
        tasks: list[dict],
    ) -> dict[int, int | None]:
        try:
            data = json.loads(_strip_markdown_fence(raw))
        except (AttributeError, TypeError, json.JSONDecodeError):
            return {}
        if not isinstance(data, dict):
            return {}
        raw_matches = data.get("matches")
        if not isinstance(raw_matches, list):
            return {}

        allowed_numbers = {item["number"] for item in numbered_items}
        allowed_task_ids = {
            task_id for task in tasks if (task_id := _as_int(task.get("id"))) is not None
        }
        matches: dict[int, int | None] = {}

        for match in raw_matches:
            if not isinstance(match, dict):
                continue
            number = _as_int(match.get("number"))
            task_id = _as_int(match.get("task_id"))
            if number not in allowed_numbers:
                continue
            if match.get("task_id") is not None and task_id not in allowed_task_ids:
                continue
            matches[number] = task_id

        return matches


def _strip_markdown_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        _, separator, text = text.partition("\n")
        if not separator:
            return ""
    if text.endswith("```"):
        text = text.rsplit("```", 1)[0]
    return text


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
