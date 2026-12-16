from __future__ import annotations

from copy import deepcopy

from app.domain.entities.note_notion_config import NoteNotionConfig
from app.domain.exceptions import SetupIncompleteError, TableNotSuitableError, TokenNotFoundError
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.database.repositories.setup_session_repo import SetupSessionRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.schema_reader import FieldInfo, SchemaReader
from app.infrastructure.notion.url_parser import extract_database_id


class NoteNotionSetupUseCase:
    """Restart-safe wizard state for an optional, separate notes database."""

    def __init__(
        self,
        user_repo: UserRepo,
        token_repo: TokenRepo,
        config_repo: NoteNotionConfigRepo,
        session_repo: SetupSessionRepo,
        encryption: TokenEncryption,
        notion_factory: NotionClientFactory,
        schema_reader: SchemaReader,
    ) -> None:
        self._users = user_repo
        self._tokens = token_repo
        self._configs = config_repo
        self._sessions = session_repo
        self._encryption = encryption
        self._notion_factory = notion_factory
        self._schema_reader = schema_reader

    async def begin(self, user_id: int, chat_id: int, message_id: int) -> bool:
        has_token = await self._tokens.get_token(user_id) is not None
        session = await self._sessions.get_or_create(user_id)
        session.state = "notes_waiting_link" if has_token else "notes_waiting_token"
        session.data_json = {
            "control_chat_id": chat_id,
            "control_message_id": message_id,
        }
        await self._sessions.update(session)
        return not has_token

    async def validate_and_stage_token(
        self, user_id: int, username: str | None, raw_token: str
    ) -> None:
        await self._notion_factory.validate_token(raw_token)
        await self._users.get_or_create(user_id, username)
        session = await self._sessions.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        data["candidate_token"] = self._encryption.encrypt(raw_token).decode("ascii")
        session.state = "notes_waiting_link"
        session.data_json = data
        await self._sessions.update(session)

    async def read_database(
        self, user_id: int, notion_url: str
    ) -> tuple[list[FieldInfo], list[FieldInfo]]:
        session = await self._sessions.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        token = await self._token_for(user_id, data)
        database_id = extract_database_id(notion_url)
        client = self._notion_factory.create(token)
        try:
            fields = await self._schema_reader.read_schema(client, database_id)
        finally:
            await client.aclose()
        titles = self._schema_reader.filter_by_types(fields, {"title"})
        rich_text = self._schema_reader.filter_by_types(fields, {"rich_text"})
        if not titles or not rich_text:
            raise TableNotSuitableError(
                "Для заметок нужны свойства типа title и rich_text."
            )
        data.update({
            "database_id": database_id,
            "fields": [field.to_dict() for field in fields],
        })
        session.state = "notes_waiting_title"
        session.data_json = data
        await self._sessions.update(session)
        return titles, rich_text

    async def set_title_field(self, user_id: int, field_name: str) -> list[FieldInfo]:
        session = await self._sessions.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        self._require(data, "database_id", "fields")
        fields = [FieldInfo.from_dict(raw) for raw in data["fields"]]
        if not any(field.name == field_name and field.field_type == "title" for field in fields):
            raise SetupIncompleteError()
        data["title_field"] = field_name
        session.state = "notes_waiting_content"
        session.data_json = data
        await self._sessions.update(session)
        return self._schema_reader.filter_by_types(fields, {"rich_text"})

    async def finish(self, user_id: int, content_field: str) -> NoteNotionConfig:
        session = await self._sessions.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        self._require(data, "database_id", "fields", "title_field")
        fields = [FieldInfo.from_dict(raw) for raw in data["fields"]]
        if not any(field.name == content_field and field.field_type == "rich_text" for field in fields):
            raise SetupIncompleteError()
        candidate = data.get("candidate_token")
        if isinstance(candidate, str):
            await self._tokens.save_token(user_id, candidate.encode("ascii"))
        config = await self._configs.save(
            user_id, data["database_id"], data["title_field"], content_field
        )
        await self._sessions.delete(user_id)
        return config

    async def cancel(self, user_id: int) -> None:
        await self._sessions.delete(user_id)

    async def fields_for(self, user_id: int, field_type: str) -> list[FieldInfo]:
        session = await self._sessions.get_or_create(user_id)
        fields = [FieldInfo.from_dict(raw) for raw in (session.data_json or {}).get("fields", [])]
        return [field for field in fields if field.field_type == field_type]

    async def _token_for(self, user_id: int, data: dict) -> str:
        candidate = data.get("candidate_token")
        encrypted = candidate.encode("ascii") if isinstance(candidate, str) else await self._tokens.get_token(user_id)
        if encrypted is None:
            raise TokenNotFoundError()
        return self._encryption.decrypt(encrypted)

    @staticmethod
    def _require(data: dict, *keys: str) -> None:
        if any(key not in data for key in keys):
            raise SetupIncompleteError()
