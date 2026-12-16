from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from app.infrastructure.llm.client import LLMClient

logger = logging.getLogger(__name__)

_ANALYZE_SYSTEM = (
    "Ты помощник по продуктивности. Оцени задачу по критериям SMART и GTD. "
    "Отвечай ТОЛЬКО валидным JSON без markdown."
)

_ANALYZE_PROMPT = """\
Оцени задачу по критериям SMART (Specific, Measurable) и GTD (Next Action).

Задача ТРЕБУЕТ проработки (needs_clarification=true) если:
- Использует абстрактные глаголы: "разобраться", "изучить", "подумать", "доделать"
- Это описание проблемы, а не действия: "не работает X", "проблема с Y"
- Непонятно, как определить, что задача выполнена
- Слишком широкий scope для одного действия

Задача БЫСТРАЯ (needs_clarification=false) если:
- Конкретный глагол + объект: "написать Диме", "купить молоко"
- Результат очевиден, одно действие

ВАЖНО: склоняйся к needs_clarification=false. Только явно абстрактные
рабочие задачи требуют проработки.

Доступные проекты: {projects}

Задача: "{text}"

Верни ТОЛЬКО JSON:
{{
  "needs_clarification": true/false,
  "detected_project": "название строго из списка проектов или null",
  "problem_description": "краткое описание проблемы на русском или null",
  "question": "один точный уточняющий вопрос на русском или null"
}}
"""

_REFORMULATE_SYSTEM = (
    "Ты помощник по продуктивности. Верни ТОЛЬКО новое название задачи, "
    "без объяснений и без кавычек."
)

_REFORMULATE_PROMPT = """\
Переформулируй задачу в конкретное действие с понятным результатом.
Используй GTD-подход: задача = конкретное физическое действие.
Результат: одно короткое предложение.

Оригинал: {original}
Вопрос, который задавался: {question}
Ответ пользователя: {answer}
"""


@dataclass
class TaskAnalysis:
    needs_clarification: bool
    detected_project: str | None
    problem_description: str | None
    question: str | None


class TaskAnalyzer:
    def __init__(self, llm_client: LLMClient) -> None:
        self._llm = llm_client

    async def analyze(self, text: str, project_names: list[str]) -> TaskAnalysis:
        projects = ", ".join(project_names) if project_names else "нет проектов"
        prompt = _ANALYZE_PROMPT.format(text=text, projects=projects)
        raw = await self._llm.complete(prompt, system=_ANALYZE_SYSTEM)
        return self._parse(raw, project_names)

    async def reformulate(self, original: str, question: str, answer: str) -> str:
        prompt = _REFORMULATE_PROMPT.format(
            original=original, question=question, answer=answer
        )
        raw = await self._llm.complete(prompt, system=_REFORMULATE_SYSTEM)
        cleaned = raw.strip().strip('"').strip("'").strip("«»").strip()
        return cleaned or original

    @staticmethod
    def _parse(raw: str, project_names: list[str]) -> TaskAnalysis:
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text.rsplit("```", 1)[0]

        try:
            data = json.loads(text.strip())
        except (ValueError, IndexError):
            # Сбой LLM не должен мешать записать задачу — считаем её понятной.
            logger.warning("TaskAnalyzer got unparseable response: %r", raw[:200])
            return TaskAnalysis(False, None, None, None)

        project = data.get("detected_project")
        if project not in project_names:
            project = None

        return TaskAnalysis(
            needs_clarification=bool(data.get("needs_clarification", False)),
            detected_project=project,
            problem_description=data.get("problem_description"),
            question=data.get("question"),
        )
