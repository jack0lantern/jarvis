"""Configuration: loads and validates environment variables."""

import os
import sys

from dotenv import load_dotenv

load_dotenv(override=True)


class Config:
    """Validated configuration from environment variables."""

    def __init__(self):
        self.anthropic_api_key = self._require("ANTHROPIC_API_KEY")
        self.openai_api_key = self._require("OPENAI_API_KEY")
        self.daily_api_key = self._require("DAILY_API_KEY")
        self.app_secret = self._require("APP_SECRET")

        self.github_token = os.getenv("GITHUB_TOKEN", "")
        self.database_url = os.getenv("DATABASE_URL", "")

        self.api_base_url = os.getenv("API_BASE_URL", "")
        self.api_auth_token = os.getenv("API_AUTH_TOKEN", "")

        self.port = int(os.getenv("PORT", "8080"))
        self.log_level = os.getenv("LOG_LEVEL", "info").lower()
        self.tts_voice = os.getenv("TTS_VOICE", "alloy")
        self.stt_prompt = os.getenv("STT_PROMPT", "")

    def _require(self, key: str) -> str:
        val = os.getenv(key)
        if not val:
            print(f"FATAL: Missing required environment variable: {key}", file=sys.stderr)
            sys.exit(1)
        return val

    @property
    def has_database(self) -> bool:
        return bool(self.database_url)

    @property
    def has_github(self) -> bool:
        return bool(self.github_token)

    @property
    def has_api(self) -> bool:
        return bool(self.api_base_url)
