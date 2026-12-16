from __future__ import annotations

from groq import AsyncGroq


class LLMClient:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = AsyncGroq(api_key=api_key)
        self._model = model

    async def complete(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        response = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            max_tokens=2048,
        )
        return response.choices[0].message.content or ""

    async def close(self) -> None:
        await self._client.close()
