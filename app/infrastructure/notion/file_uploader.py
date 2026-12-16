from __future__ import annotations

import aiohttp


class NotionFileUploader:
    """Uploads private image bytes through Notion's direct file-upload API."""

    MAX_FILE_SIZE = 20 * 1024 * 1024

    def __init__(
        self,
        notion_version: str = "2025-09-03",
        base_url: str = "https://api.notion.com/v1",
        session_factory=aiohttp.ClientSession,
    ) -> None:
        self._version = notion_version
        self._base_url = base_url.rstrip("/")
        self._session_factory = session_factory

    async def upload(
        self, token: str, filename: str, mime_type: str, content: bytes
    ) -> str:
        if len(content) > self.MAX_FILE_SIZE:
            raise ValueError("Notion accepts files up to 20 MiB")
        headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": self._version,
        }
        async with self._session_factory() as session:
            async with session.post(
                f"{self._base_url}/file_uploads",
                json={"filename": filename, "content_type": mime_type},
                headers=headers,
            ) as response:
                created = await self._json_or_raise(response)
            upload_url = created.get("upload_url")
            upload_id = created.get("id")
            if not isinstance(upload_url, str) or not isinstance(upload_id, str):
                raise RuntimeError("Notion did not return a file upload")
            form = aiohttp.FormData()
            form.add_field("file", content, filename=filename, content_type=mime_type)
            async with session.post(upload_url, data=form, headers=headers) as response:
                uploaded = await self._json_or_raise(response)
        return uploaded.get("id") if isinstance(uploaded.get("id"), str) else upload_id

    @staticmethod
    async def _json_or_raise(response) -> dict:
        if response.status >= 400:
            raise RuntimeError(f"Notion file upload failed with HTTP {response.status}")
        payload = await response.json()
        if not isinstance(payload, dict):
            raise RuntimeError("Notion file upload returned invalid JSON")
        return payload
