"""Environment backed application settings."""

from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings loaded from environment or a local .env file."""

    data_dir: Path = Path("~/.campus_chief/").expanduser()
    llm_output_log: Path | None = None
    llm_error_log: Path | None = None
    browser_cdp_url: str = "http://127.0.0.1:9222"
    api_token: str | None = None
    llm_provider: str = "groq"
    llm_fallbacks: str = ""
    demo_mode: bool = False
    imap_host: str | None = None
    imap_user: str | None = None
    imap_app_password: str | None = None
    anthropic_api_key: str | None = None
    anthropic_model: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = None
    groq_api_key: str | None = None
    groq_model: str | None = None
    groq_vision_model: str = "qwen/qwen3.8-27b"
    doc_router_model: str = "openai/gpt-oss-20b"
    doc_repair_model: str = "openai/gpt-oss-20b"
    xai_api_key: str | None = None
    grok_model: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("data_dir", mode="after")
    @classmethod
    def _expand_data_dir(cls, value: Path) -> Path:
        """Expand ~ from .env so every component uses the same absolute data dir."""
        return value.expanduser()

    @property
    def db_path(self) -> Path:
        """Return the configured SQLite database path."""
        return self.data_dir / "user_data.db"


settings = Settings()
