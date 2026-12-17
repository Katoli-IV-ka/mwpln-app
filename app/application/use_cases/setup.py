from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass
from typing import Literal

from app.domain.entities.field_mapping import FieldMapping
from app.domain.entities.notion_config import NotionConfig
from app.domain.exceptions import (
    SetupIncompleteError,
    TableNotSuitableError,
    TokenNotFoundError,
)
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.setup_session_repo import SetupSessionRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.schema_reader import FieldInfo, SchemaReader
from app.infrastructure.notion.url_parser import extract_database_id

logger = logging.getLogger(__name__)

TITLE_TYPES = {"title"}
STATUS_TYPES = {"checkbox", "select", "status"}
DATE_TYPES = {"date"}
PROJECT_TYPES = {"relation"}
DESCRIPTION_TYPES = {"rich_text"}
_MAPPING_KEYS = (
    "title_field",
    "status_field",
    "status_type",
    "done_values",
    "date_field",
    "project_field",
    "description_field",
)
SetupMode = Literal["initial_connect", "replace_token", "replace_table"]
_SETUP_MODES = frozenset({"initial_connect", "replace_token", "replace_table"})


@dataclass(frozen=True)
class FinalizedSetup:
    mode: SetupMode
    config: NotionConfig
    requires_backfill: bool
    requires_project_mapping: bool = False


class SetupUseCase:
    def __init__(
        self,
        user_repo: UserRepo,
        token_repo: TokenRepo,
        config_repo: ConfigRepo,
        session_repo: SetupSessionRepo,
        encryption: TokenEncryption,
        notion_factory: NotionClientFactory,
        schema_reader: SchemaReader,
    ):
        self._user_repo = user_repo
        self._token_repo = token_repo
        self._config_repo = config_repo
        self._session_repo = session_repo
        self._encryption = encryption
        self._notion_factory = notion_factory
        self._schema_reader = schema_reader

    @staticmethod
    def _require_keys(data: dict, keys: list[str]) -> None:
        missing = [k for k in keys if k not in data]
        if missing:
            raise SetupIncompleteError()

    async def _ensure_setup_data(
        self, user_id: int, data: dict, keys: list[str]
    ) -> None:
        self._require_keys(data, keys)

    @staticmethod
    def _mode(data: dict) -> SetupMode:
        mode = data.get("mode")
        if mode not in _SETUP_MODES:
            raise SetupIncompleteError()
        return mode

    @staticmethod
    def _fields_to_payload(fields: list[FieldInfo]) -> list[dict]:
        return [f.to_dict() for f in fields]

    @staticmethod
    def _fields_from_payload(data: dict) -> list[FieldInfo]:
        return [FieldInfo.from_dict(f) for f in data["fields"]]

    async def begin(
        self, user_id: int, mode: SetupMode, chat_id: int, message_id: int
    ) -> None:
        if mode not in _SETUP_MODES:
            raise SetupIncompleteError()
        session = await self._session_repo.get_or_create(user_id)
        session.state = "waiting_token" if mode != "replace_table" else "waiting_link"
        session.data_json = {
            "mode": mode,
            "control_chat_id": chat_id,
            "control_message_id": message_id,
        }
        await self._session_repo.update(session)

    async def stage_candidate_token(
        self, user_id: int, encrypted_token: bytes
    ) -> None:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        self._require_keys(data, ["mode", "control_chat_id", "control_message_id"])
        if self._mode(data) == "replace_table":
            raise SetupIncompleteError()
        data["candidate_token"] = encrypted_token.decode("ascii")
        session.state = "waiting_link"
        session.data_json = data
        await self._session_repo.update(session)

    async def cancel(self, user_id: int) -> SetupMode | None:
        session = await self._session_repo.get_or_create(user_id)
        data = session.data_json or {}
        mode = data.get("mode")
        await self._session_repo.delete(user_id)
        return mode if mode in _SETUP_MODES else None

    async def _setup_token(self, user_id: int, data: dict) -> str:
        candidate = data.get("candidate_token")
        encrypted = (
            candidate.encode("ascii")
            if isinstance(candidate, str)
            else await self._token_repo.get_token(user_id)
        )
        if not encrypted:
            raise TokenNotFoundError()
        return self._encryption.decrypt(encrypted)

    async def start_setup(
        self, user_id: int, notion_url: str
    ) -> tuple[str, list[FieldInfo], list[FieldInfo]]:
        """Returns (database_id, all_fields, title_fields)."""
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        token = await self._setup_token(user_id, data)

        database_id = extract_database_id(notion_url)
        client = self._notion_factory.create(token)
        try:
            fields = await self._schema_reader.read_schema(client, database_id)
        finally:
            await client.aclose()

        title_fields = self._schema_reader.filter_by_types(fields, TITLE_TYPES)
        if not title_fields:
            raise TableNotSuitableError("В таблице отсутствует поле типа title.")

        session.state = "waiting_title"
        for key in (
            "title_field", "status_field", "status_type", "done_values",
            "date_field", "project_field", "description_field",
        ):
            data.pop(key, None)
        data.update({
            "database_id": database_id,
            "fields": self._fields_to_payload(fields),
        })
        session.data_json = data
        await self._session_repo.update(session)

        return database_id, fields, title_fields

    async def set_title_field(
        self, user_id: int, field_name: str
    ) -> list[FieldInfo]:
        """Save title field, return status-compatible fields."""
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        await self._ensure_setup_data(user_id, data, ["fields"])
        data["title_field"] = field_name
        session.state = "waiting_status"
        session.data_json = data
        await self._session_repo.update(session)

        all_fields = self._fields_from_payload(data)
        return self._schema_reader.filter_by_types(all_fields, STATUS_TYPES)

    async def set_status_field(
        self, user_id: int, field_name: str
    ) -> tuple[str, list[str]]:
        """Save status field. Returns (field_type, options_for_done_values).
        If checkbox, options will be empty (auto-done)."""
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        await self._ensure_setup_data(user_id, data, ["fields", "title_field"])
        data["status_field"] = field_name

        all_fields = self._fields_from_payload(data)
        field_info = next(
            (f for f in all_fields if f.name == field_name), None
        )
        field_type = field_info.field_type if field_info else "checkbox"
        data["status_type"] = field_type

        if field_type == "checkbox":
            data["done_values"] = []
            session.state = "waiting_date"
        else:
            session.state = "waiting_done_values"

        session.data_json = data
        await self._session_repo.update(session)

        options = field_info.options if field_info else []
        return field_type, options

    async def set_done_values(self, user_id: int, values: list[str]) -> None:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        await self._ensure_setup_data(
            user_id, data, ["fields", "title_field", "status_field", "status_type"]
        )
        data["done_values"] = values
        session.state = "waiting_date"
        session.data_json = data
        await self._session_repo.update(session)

    async def get_date_fields(self, user_id: int) -> list[FieldInfo]:
        session = await self._session_repo.get_or_create(user_id)
        await self._ensure_setup_data(
            user_id,
            session.data_json,
            ["fields", "title_field", "status_field", "status_type"],
        )
        all_fields = self._fields_from_payload(session.data_json)
        return self._schema_reader.filter_by_types(all_fields, DATE_TYPES)

    async def set_date_field(self, user_id: int, field_name: str | None) -> None:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        await self._ensure_setup_data(
            user_id, data, ["fields", "title_field", "status_field", "status_type"]
        )
        data["date_field"] = field_name
        session.state = "waiting_project"
        session.data_json = data
        await self._session_repo.update(session)

    async def get_project_fields(self, user_id: int) -> list[FieldInfo]:
        session = await self._session_repo.get_or_create(user_id)
        await self._ensure_setup_data(
            user_id,
            session.data_json,
            ["fields", "title_field", "status_field", "status_type"],
        )
        all_fields = self._fields_from_payload(session.data_json)
        relation_fields = self._schema_reader.filter_by_types(all_fields, PROJECT_TYPES)
        return [f for f in relation_fields if f.relation_is_external]

    async def set_project_field(self, user_id: int, field_name: str | None) -> None:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        await self._ensure_setup_data(
            user_id, data, ["fields", "title_field", "status_field", "status_type"]
        )
        data["project_field"] = field_name
        session.state = "waiting_description"
        session.data_json = data
        await self._session_repo.update(session)

    async def get_description_fields(self, user_id: int) -> list[FieldInfo]:
        session = await self._session_repo.get_or_create(user_id)
        await self._ensure_setup_data(
            user_id,
            session.data_json,
            ["fields", "title_field", "status_field", "status_type"],
        )
        all_fields = self._fields_from_payload(session.data_json)
        return self._schema_reader.filter_by_types(all_fields, DESCRIPTION_TYPES)

    async def set_description_field(
        self, user_id: int, field_name: str | None
    ) -> None:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        await self._ensure_setup_data(
            user_id,
            data,
            ["fields", "title_field", "status_field", "status_type", "project_field"],
        )
        data["description_field"] = field_name
        session.state = "waiting_mapping_confirmation"
        session.data_json = data
        await self._session_repo.update(session)

    async def preview_mappings(self, user_id: int) -> list[FieldMapping]:
        session = await self._session_repo.get_or_create(user_id)
        return self.build_mappings(deepcopy(session.data_json or {}))

    async def restart_mapping(self, user_id: int) -> list[FieldInfo]:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        self._require_keys(data, ["mode", "database_id", "fields"])
        for key in _MAPPING_KEYS:
            data.pop(key, None)
        session.state = "waiting_title"
        session.data_json = data
        await self._session_repo.update(session)
        return self._schema_reader.filter_by_types(
            self._fields_from_payload(data), TITLE_TYPES
        )

    @classmethod
    def build_mappings(cls, data: dict) -> list[FieldMapping]:
        cls._require_keys(
            data,
            [
                "mode", "database_id", "fields", "title_field",
                "status_field", "status_type", "description_field",
            ],
        )
        status_type = NotionFieldType(data["status_type"])
        if status_type != NotionFieldType.CHECKBOX and not data.get("done_values"):
            raise SetupIncompleteError()

        mappings = [
            FieldMapping(
                role=FieldRole.TITLE,
                field_name=data["title_field"],
                field_type=NotionFieldType.TITLE,
            )
        ]

        extra = {}
        if status_type != NotionFieldType.CHECKBOX:
            extra["done_values"] = data.get("done_values", [])
        mappings.append(FieldMapping(
            role=FieldRole.STATUS,
            field_name=data["status_field"],
            field_type=status_type,
            extra_config=extra,
        ))

        if data.get("date_field"):
            mappings.append(FieldMapping(
                role=FieldRole.DATE,
                field_name=data["date_field"],
                field_type=NotionFieldType.DATE,
            ))

        if data.get("project_field"):
            project_field_name = data["project_field"]
            all_fields = cls._fields_from_payload(data)
            field_info = next(
                (f for f in all_fields if f.name == project_field_name), None
            )
            project_type = (
                NotionFieldType(field_info.field_type)
                if field_info
                else NotionFieldType.RELATION
            )
            mappings.append(FieldMapping(
                role=FieldRole.PROJECT,
                field_name=project_field_name,
                field_type=project_type,
                extra_config={
                    "relation_database_id": field_info.relation_database_id,
                    "relation_data_source_id": field_info.relation_data_source_id,
                } if field_info else {},
            ))

        if data.get("description_field"):
            mappings.append(FieldMapping(
                role=FieldRole.DESCRIPTION,
                field_name=data["description_field"],
                field_type=NotionFieldType.RICH_TEXT,
            ))
        return mappings

    async def finalize_setup(self, user_id: int) -> FinalizedSetup:
        session = await self._session_repo.get_or_create(user_id)
        data = deepcopy(session.data_json or {})
        mappings = self.build_mappings(data)
        mode = self._mode(data)

        requires_backfill = mode in {"initial_connect", "replace_table"}
        requires_project_mapping = any(
            mapping.role == FieldRole.PROJECT
            and mapping.field_type == NotionFieldType.RELATION
            for mapping in mappings
        )
        await self._config_repo.deactivate_all(user_id)
        config = await self._config_repo.save_config(
            user_id,
            data["database_id"],
            mappings,
            sync_ready=not (requires_backfill or requires_project_mapping),
        )
        candidate = data.get("candidate_token")
        if isinstance(candidate, str):
            await self._token_repo.save_token(user_id, candidate.encode("ascii"))
        data["finalized_config_id"] = config.id
        data["requires_project_mapping"] = requires_project_mapping
        session.state = "waiting_project_mapping" if requires_project_mapping else "finalized"
        session.data_json = data
        await self._session_repo.update(session)

        logger.info("Setup finalized for user %d, config %d", user_id, config.id)
        return FinalizedSetup(
            mode=mode,
            config=config,
            requires_backfill=requires_backfill,
            requires_project_mapping=requires_project_mapping,
        )

    async def complete_setup(self, user_id: int) -> None:
        await self._session_repo.delete(user_id)
