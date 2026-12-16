from __future__ import annotations

from app.messages import Common


class BotDomainError(Exception):
    pass


class TokenNotFoundError(BotDomainError):
    def __init__(self) -> None:
        super().__init__(Common.TOKEN_NOT_FOUND)


class ConfigNotFoundError(BotDomainError):
    def __init__(self) -> None:
        super().__init__(Common.CONFIG_NOT_FOUND)


class SchemaChangedError(BotDomainError):
    def __init__(self, field_name: str, detail: str = "") -> None:
        self.field_name = field_name
        super().__init__(Common.schema_changed(field_name, detail))


class NotionAuthError(BotDomainError):
    def __init__(self, detail: str = "") -> None:
        message = Common.NOTION_AUTH_ERROR
        if detail:
            message += f" ({detail})"
        super().__init__(message)


class SetupIncompleteError(BotDomainError):
    def __init__(self) -> None:
        super().__init__(Common.SETUP_INCOMPLETE)


class InvalidNotionUrlError(BotDomainError):
    def __init__(self) -> None:
        super().__init__(Common.INVALID_NOTION_URL)


class TableNotSuitableError(BotDomainError):
    def __init__(self, reason: str = "") -> None:
        message = Common.TABLE_NOT_SUITABLE
        if reason:
            message += f" {reason}"
        super().__init__(message)


class ProjectNameConflict(BotDomainError):
    pass


class ProjectMappingConflict(BotDomainError):
    pass
