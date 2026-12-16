from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

TELEGRAM_WEBHOOK_PATH = "/telegram/webhook"
NOTION_WEBHOOK_PATH = "/notion/webhook"


class Settings(BaseSettings):
    # extra="ignore": .env и переменные окружения — общие для всего проекта и
    # переживают его версии. Устаревшая переменная от прошлой версии не должна
    # ронять бот на старте.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    bot_token: str
    bot_username: str = ""
    master_encryption_key: str
    database_url: str = "postgresql+asyncpg://bot:bot@localhost:55432/notion_bot"
    log_level: str = "INFO"

    # Сервер. Пустой public_url = режим long polling: вебхуку нужен публичный
    # HTTPS-адрес, которого при локальной разработке обычно нет.
    public_url: str = ""
    telegram_webhook_secret: str = ""
    port: int = 8080

    # Notion
    notion_timeout_seconds: float = 30.0
    notion_api_version: str = "2025-09-03"

    # Синхронизация
    sync_enabled: bool = True
    sync_poll_interval_seconds: int = 180
    reminder_poll_interval_seconds: int = 30
    # verification_token подписки Notion-вебхука. Пусто — вебхук выключен,
    # синхронизация идёт только периодическим опросом.
    notion_webhook_secret: str = ""

    # LLM
    groq_api_key: str = ""
    llm_model: str = "llama-3.1-8b-instant"
    voice_transcription_model: str = "whisper-large-v3-turbo"

    @property
    def webhook_mode(self) -> bool:
        """Вебхук требует публичного HTTPS-адреса; без него — long polling."""
        return bool(self.public_url)

    @property
    def telegram_webhook_url(self) -> str:
        return f"{self.public_url.rstrip('/')}{TELEGRAM_WEBHOOK_PATH}"

    @property
    def notion_webhook_url(self) -> str:
        return f"{self.public_url.rstrip('/')}{NOTION_WEBHOOK_PATH}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
