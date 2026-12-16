from __future__ import annotations

import asyncio
import logging

from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.database.repositories.note_repo import NoteRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.file_uploader import NotionFileUploader
from app.infrastructure.notion.note_creator import NoteNotionCreator

logger = logging.getLogger(__name__)


class NoteNotionSync:
    """Best-effort sync of local inbox notes to a separate Notion database."""

    def __init__(
        self,
        session_factory,
        encryption: TokenEncryption,
        notion_factory: NotionClientFactory,
        creator: NoteNotionCreator,
        uploader: NotionFileUploader,
        enabled: bool = True,
    ) -> None:
        self._session_factory = session_factory
        self._encryption = encryption
        self._notion_factory = notion_factory
        self._creator = creator
        self._uploader = uploader
        self._enabled = enabled
        self._scheduled_users: set[int] = set()

    def schedule_sync(self, user_id: int) -> None:
        if not self._enabled or user_id in self._scheduled_users:
            return
        self._scheduled_users.add(user_id)
        asyncio.create_task(self._safe_sync_user(user_id))

    async def sync_all(self) -> None:
        async with self._session_factory() as session:
            configs = await NoteNotionConfigRepo(session).list_active()
        for config in configs:
            await self.sync_user(config.user_id)

    async def sync_user(self, user_id: int) -> None:
        if not self._enabled:
            return
        async with self._session_factory() as session:
            config = await NoteNotionConfigRepo(session).get_active(user_id)
            encrypted_token = await TokenRepo(session).get_token(user_id)
            notes = await NoteRepo(session).list_dirty_for_user(user_id)
        if config is None or encrypted_token is None or not notes:
            return

        token = self._encryption.decrypt(encrypted_token)
        client = self._notion_factory.create(token)
        try:
            for note in notes:
                if note.id is not None:
                    await self._sync_note(client, config, note, token)
        finally:
            await client.aclose()

    async def _sync_note(self, client, config, note, token: str) -> None:
        assert note.id is not None
        try:
            page_id = note.notion_page_id
            if not page_id:
                page_id = await self._creator.create_page(client, config, note)
                async with self._session_factory() as session:
                    await NoteRepo(session).set_notion_page_id(note.user_id, note.id, page_id)
                    await session.commit()

            async with self._session_factory() as session:
                attachments = await NoteRepo(session).list_unattached_images(note.user_id, note.id)
            for attachment in attachments:
                if attachment.id is None:
                    continue
                upload_id = await self._uploader.upload(
                    token,
                    attachment.filename,
                    attachment.mime_type,
                    attachment.content_bytes,
                )
                block_id = await self._creator.append_image(client, page_id, upload_id)
                async with self._session_factory() as session:
                    await NoteRepo(session).mark_image_attached(note.user_id, attachment.id, block_id)
                    await session.commit()

            async with self._session_factory() as session:
                repo = NoteRepo(session)
                if await repo.mark_synced(note.user_id, note.id):
                    await NoteNotionConfigRepo(session).touch_last_synced(note.user_id)
                await session.commit()
        except Exception as exc:
            logger.warning("Inbox note sync failed note_id=%d error=%s", note.id, type(exc).__name__)

    async def _safe_sync_user(self, user_id: int) -> None:
        try:
            await self.sync_user(user_id)
        except Exception as exc:
            logger.warning("Inbox notes sync failed user_id=%d error=%s", user_id, type(exc).__name__)
        finally:
            self._scheduled_users.discard(user_id)
