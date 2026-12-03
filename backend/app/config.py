"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for PulseGym."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    port: int = 8686
    db_path: str = "/data/pulsegym.db"
    static_dir: str = "/app/static"

    # OpenGym source settings
    opengym_data_dir: str = "/opengym-data"
    opengym_user_id: str = ""
    sync_interval_minutes: int = 15

    # Android Health Connect Webhook security
    webhook_secret: str = "change-me-to-a-long-random-secret"

    # OpenAI Speech-to-Text & Coaching
    openai_api_key: str = ""
    openai_transcribe_model: str = "gpt-4o-transcribe"
    openai_coach_model: str = "gpt-4o-mini"

    # Optional Google Health API OAuth 2.0
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "https://server.tail2d2f40.ts.net:8686/api/sync/google/callback"

    # Companion Journal App (for 1-click switcher & internal reverse proxy)
    journal_url: str = "/journal/"
    journal_internal_url: str = "http://journal:8000"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
