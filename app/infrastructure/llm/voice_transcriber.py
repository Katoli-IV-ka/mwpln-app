from __future__ import annotations

from groq import AsyncGroq


class VoiceTranscriber:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = AsyncGroq(api_key=api_key)
        self._model = model

    async def transcribe(self, audio: bytes, mime_type: str) -> str:
        extension = {"audio/webm": "webm", "audio/mpeg": "mp3", "audio/mp4": "m4a",
                     "audio/x-m4a": "m4a", "audio/wav": "wav"}.get(mime_type, "ogg")
        response = await self._client.audio.transcriptions.create(
            file=("voice." + extension, audio, mime_type),
            model=self._model,
            language="ru",
            response_format="json",
            temperature=0,
        )
        return (response.text or "").strip()

    async def close(self) -> None:
        await self._client.close()
