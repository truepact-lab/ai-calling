"""Centralized environment loading and validation for TRUEPACT AI Voice Agent."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Load backend/.env before Pydantic initializes settings.
load_dotenv()


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Server & tunneling
    public_base_url: str = Field(default="http://localhost:8000", alias="PUBLIC_BASE_URL")
    frontend_origin: str = Field(default="http://localhost:5173", alias="FRONTEND_ORIGIN")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Gemini Flash AI brain
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_MODEL")

    # Telephony
    telephony_provider: Literal["exotel", "twilio"] = Field(
        default="exotel", alias="TELEPHONY_PROVIDER"
    )

    # Exotel (India +91 default)
    exotel_sid: str = Field(default="", alias="EXOTEL_SID")
    exotel_api_key: str = Field(default="", alias="EXOTEL_API_KEY")
    exotel_token: str = Field(default="", alias="EXOTEL_TOKEN")
    exotel_phone_number: str = Field(default="", alias="EXOTEL_PHONE_NUMBER")
    exotel_subdomain: str = Field(default="api.exotel.com", alias="EXOTEL_SUBDOMAIN")
    exotel_app_id: str = Field(default="", alias="EXOTEL_APP_ID")

    # Twilio
    twilio_account_sid: str = Field(default="", alias="TWILIO_ACCOUNT_SID")
    twilio_auth_token: str = Field(default="", alias="TWILIO_AUTH_TOKEN")
    twilio_phone_number: str = Field(default="", alias="TWILIO_PHONE_NUMBER")

    # STT (Deepgram Nova-2 primary, Sarvam AI fallback)
    stt_provider: Literal["deepgram", "sarvam"] = Field(
        default="deepgram", alias="STT_PROVIDER"
    )
    deepgram_api_key: str = Field(default="", alias="DEEPGRAM_API_KEY")
    sarvam_api_key: str = Field(default="", alias="SARVAM_API_KEY")
    sarvam_language_code: str = Field(default="en-IN", alias="SARVAM_LANGUAGE_CODE")

    # TTS (ElevenLabs Flash v2.5)
    elevenlabs_api_key: str = Field(default="", alias="ELEVENLABS_API_KEY")
    elevenlabs_voice_id: str = Field(
        default="JBFqnCBsd6RMkjVDRZzb", alias="ELEVENLABS_VOICE_ID"
    )
    elevenlabs_model_id: str = Field(
        default="eleven_flash_v2_5", alias="ELEVENLABS_MODEL_ID"
    )

    # WhatsApp webhook / BSP
    whatsapp_provider: Literal["meta", "interakt", "wati", "generic"] = Field(
        default="meta", alias="WHATSAPP_PROVIDER"
    )
    whatsapp_api_url: str = Field(default="", alias="WHATSAPP_API_URL")
    whatsapp_api_token: str = Field(default="", alias="WHATSAPP_API_TOKEN")

    # Supabase
    supabase_url: str = Field(default="", alias="SUPABASE_URL")
    supabase_key: str = Field(default="", alias="SUPABASE_KEY")

    @field_validator("public_base_url", "frontend_origin", mode="before")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return (value or "").strip().rstrip("/")

    @field_validator("telephony_provider", "stt_provider", "whatsapp_provider", mode="before")
    @classmethod
    def lowercase_provider(cls, value: str) -> str:
        return (value or "").strip().lower()

    @property
    def ws_base_url(self) -> str:
        """Convert PUBLIC_BASE_URL (http/https) into a ws/wss base URL."""
        if self.public_base_url.startswith("https://"):
            return "wss://" + self.public_base_url[len("https://") :]
        if self.public_base_url.startswith("http://"):
            return "ws://" + self.public_base_url[len("http://") :]
        return f"wss://{self.public_base_url}"

    @property
    def cors_origins(self) -> list[str]:
        origins = [o.strip().rstrip("/") for o in self.frontend_origin.split(",") if o.strip()]
        defaults = ["http://localhost:5173", "http://127.0.0.1:5173"]
        for d in defaults:
            if d not in origins:
                origins.append(d)
        return origins

    @property
    def is_supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key and "your-" not in self.supabase_url)

    @property
    def is_gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and "your_" not in self.gemini_api_key)

    @property
    def is_deepgram_configured(self) -> bool:
        return bool(self.deepgram_api_key and "your_" not in self.deepgram_api_key)

    @property
    def is_sarvam_configured(self) -> bool:
        return bool(self.sarvam_api_key and "your_" not in self.sarvam_api_key)

    @property
    def is_elevenlabs_configured(self) -> bool:
        return bool(self.elevenlabs_api_key and "your_" not in self.elevenlabs_api_key)

    @property
    def is_whatsapp_configured(self) -> bool:
        return bool(
            self.whatsapp_api_url
            and self.whatsapp_api_token
            and "your_" not in self.whatsapp_api_token
            and "YOUR_" not in self.whatsapp_api_url
        )

    @property
    def is_telephony_configured(self) -> bool:
        if self.telephony_provider == "exotel":
            return bool(
                self.exotel_sid
                and self.exotel_api_key
                and self.exotel_token
                and self.exotel_phone_number
                and "your_" not in self.exotel_sid
            )
        return bool(
            self.twilio_account_sid
            and self.twilio_auth_token
            and self.twilio_phone_number
            and "your_" not in self.twilio_account_sid
        )

    def integration_status(self) -> dict[str, object]:
        return {
            "supabase": self.is_supabase_configured,
            "gemini": self.is_gemini_configured,
            "telephony": self.is_telephony_configured,
            "telephony_provider": self.telephony_provider,
            "stt_primary": self.stt_provider,
            "deepgram": self.is_deepgram_configured,
            "sarvam": self.is_sarvam_configured,
            "elevenlabs": self.is_elevenlabs_configured,
            "whatsapp": self.is_whatsapp_configured,
            "whatsapp_provider": self.whatsapp_provider,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    settings = Settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    return settings
