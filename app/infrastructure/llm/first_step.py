from __future__ import annotations

from app.infrastructure.llm.client import LLMClient

_SYSTEM = (
    "Ты помощник по продуктивности. Верни ТОЛЬКО одно предложение — "
    "первое физическое действие. Без пояснений, без кавычек, без списка."
)

_PROMPT = """\
Задача: "{title}"
Проект: {project}

Назови ОДНО конкретное физическое действие на 5-10 минут, с которого начать
выполнение этой задачи. Действие должно быть настолько конкретным, чтобы его
можно было выполнить не раздумывая (например: "открыть терминал, перейти в
~/project и запустить pytest").

Ответ — одно короткое предложение.
"""


class FirstStepGenerator:
    def __init__(self, llm_client: LLMClient) -> None:
        self._llm = llm_client

    async def generate(self, title: str, project_name: str | None) -> str | None:
        prompt = _PROMPT.format(title=title, project=project_name or "без проекта")
        raw = await self._llm.complete(prompt, system=_SYSTEM)
        cleaned = raw.strip().strip('"').strip("'").strip()
        return cleaned or None
