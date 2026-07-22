"""Environment-driven configuration for the GenAI content service."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Google AI Studio ---
    google_api_key: str = ""

    # --- Models ---
    planning_model: str = "gemini-3.6-flash"
    image_model: str = "gemini-3.1-flash-image"
    video_model: str = "veo-3.1-generate-preview"

    # --- Storage / serving ---
    static_dir: str = "./static"
    public_base_url: str = "http://localhost:8000"

    # --- Video polling ---
    video_poll_interval_seconds: int = 10
    video_poll_timeout_seconds: int = 600

    # --- Logging ---
    log_level: str = "INFO"
    log_json: bool = True

    @property
    def static_url_prefix(self) -> str:
        return "/static"


# ---------------------------------------------------------------------------
# Pricing table (USD). Prices are per-unit and easy to keep in one place.
# Update these to match the current Google AI Studio pricing sheet.
# ---------------------------------------------------------------------------
PRICING = {
    # text / planning models: price per 1M tokens
    "gemini-3.6-flash": {
        "input_per_1m_tokens": 0.30,
        "output_per_1m_tokens": 2.50,
    },
    # image model: token pricing for the text side + flat price per generated image
    "gemini-3.1-flash-image": {
        "input_per_1m_tokens": 0.30,
        "output_per_1m_tokens": 2.50,
        "per_image": 0.039,
    },
    # video model: flat price per generated second of video
    "veo-3.1-generate-preview": {
        "per_second": 0.40,
    },
}


@lru_cache
def get_settings() -> Settings:
    return Settings()
