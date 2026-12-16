from __future__ import annotations

from app.infrastructure.llm.client import LLMClient

_SMART_SYSTEM = (
    "Ты помощник по продуктивности. Составь описание задачи по SMART "
    "на русском: конкретный результат, измеримый критерий готовности, "
    "реалистичный объём, связь с целью и срок или явное отсутствие срока. "
    "Не добавляй вступление или кавычки."
)
_STEPS_SYSTEM = (
    "Ты помощник по продуктивности. Разбей задачу на очень простые "
    "выполнимые шаги. Верни только список; каждая строка начинается с '- '."
)
_PROMPT = "Задача: {title}\nПроект: {project}\nТекущее описание: {description}"


class TaskContentGenerator:
    def __init__(self, llm_client: LLMClient) -> None:
        self._llm = llm_client

    async def generate_smart_description(
        self, title: str, project_name: str | None, description: str | None
    ) -> str | None:
        return await self._generate(_SMART_SYSTEM, title, project_name, description)

    async def generate_simple_steps(
        self, title: str, project_name: str | None, description: str | None
    ) -> str | None:
        return await self._generate(_STEPS_SYSTEM, title, project_name, description)

    async def _generate(
        self, system: str, title: str, project_name: str | None, description: str | None
    ) -> str | None:
        raw = await self._llm.complete(
            _PROMPT.format(
                title=title,
                project=project_name or "без проекта",
                description=description or "нет",
            ),
            system=system,
        )
        cleaned = raw.strip().strip('"').strip("'").strip()
        return cleaned or None
