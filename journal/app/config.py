from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-3.8-flash"
    GEMINI_COACH_MODEL: Optional[str] = None
    GEMINI_LIVE_MODEL: str = "gemini-2.5-flash-native-audio-preview-12-2025"
    DATABASE_URL: str = "sqlite:///./journal.db"
    MEDIA_DIR: str = "./data/media"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = False

    # Optional read-only openGym DATA_DIR integration
    OPENGYM_DATA_DIR: Optional[str] = None
    OPENGYM_UID: Optional[str] = None

    # Subpath when reverse-proxied under PulseGym (e.g. "/journal")
    BASE_PATH: str = "/journal"

    # Companion PulseGym App (for 1-click switcher & internal health-data chat)
    PULSEGYM_URL: str = "/"
    PULSEGYM_INTERNAL_URL: str = "http://pulsegym:8686"

    @property
    def base_path_prefix(self) -> str:
        val = (self.BASE_PATH or "").strip().rstrip("/")
        if not val or val == "/":
            return ""
        return val if val.startswith("/") else f"/{val}"

    # Monthly AI budget cap & configurable token pricing (EUR per 1M tokens)
    MONTHLY_BUDGET_CAP_EUR: float = 10.0
    MONTHLY_BUDGET_WARN_EUR: float = 7.0
    MONTHLY_BUDGET_RESERVE_EUR: float = 9.0  # Above 9 EUR only capture/followup allowed

    FLASH_INPUT_EUR_PER_1M: float = 0.30
    FLASH_AUDIO_INPUT_EUR_PER_1M: float = 1.00
    FLASH_OUTPUT_EUR_PER_1M: float = 2.50
    PRO_INPUT_EUR_PER_1M: float = 1.25
    PRO_OUTPUT_EUR_PER_1M: float = 10.00

    # Optional Google Cloud BigQuery Billing Export + auto-aggregating monthly credits
    BIGQUERY_BILLING_TABLE: Optional[str] = None
    GCP_SERVICE_ACCOUNT_JSON: Optional[str] = None
    GCP_STARTING_CREDIT_EUR: float = 0.0
    GCP_MONTHLY_CREDIT_EUR: float = 8.99
    GCP_CREDIT_START_MONTH: Optional[str] = None  # YYYY-MM, e.g. 2026-12

    # Optional Web Push VAPID configuration (auto-generated & persisted if omitted)
    VAPID_PUBLIC_KEY: Optional[str] = None
    VAPID_PRIVATE_KEY: Optional[str] = None
    VAPID_SUBJECT: str = "mailto:journal@pulsegym.local"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def effective_coach_model(self) -> str:
        return self.GEMINI_COACH_MODEL or self.GEMINI_MODEL

    @property
    def media_path(self) -> Path:
        return Path(self.MEDIA_DIR)

    @property
    def opengym_data_path(self) -> Optional[Path]:
        raw = (self.OPENGYM_DATA_DIR or "").strip()
        return Path(raw) if raw else None


settings = Settings()
