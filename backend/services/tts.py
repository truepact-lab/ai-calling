"""ElevenLabs Flash v2.5 low-latency streaming TTS client."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Optional

import httpx

from config import Settings, get_settings

logger = logging.getLogger(__name__)


class ElevenLabsTTSService:
    """Streams synthesized telephony audio from ElevenLabs Flash v2.5."""

    BASE_URL = "https://api.elevenlabs.io/v1/text-to-speech"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    async def stream_speech(
        self,
        text: str,
        output_format: str = "pcm_8000",
        chunk_size: int = 1600,
    ) -> AsyncIterator[bytes]:
        """Yield raw audio chunks in the requested telephony format.

        Supported formats include `pcm_8000` (Exotel) and `ulaw_8000` (Twilio).
        """
        cleaned = (text or "").strip()
        if not cleaned:
            return

        if not self.settings.is_elevenlabs_configured:
            logger.warning(
                "ElevenLabs API key not configured; cannot synthesize: %r", cleaned[:80]
            )
            return

        voice_id = self.settings.elevenlabs_voice_id
        url = f"{self.BASE_URL}/{voice_id}/stream"
        params = {
            "output_format": output_format,
            "optimize_streaming_latency": "3",
        }
        headers = {
            "xi-api-key": self.settings.elevenlabs_api_key,
            "Content-Type": "application/json",
            "Accept": "application/octet-stream",
        }
        payload = {
            "text": cleaned,
            "model_id": self.settings.elevenlabs_model_id,
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.78,
                "style": 0.15,
                "use_speaker_boost": True,
            },
        }

        buffer = bytearray()
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0)) as client:
            async with client.stream(
                "POST", url, params=params, headers=headers, json=payload
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise RuntimeError(
                        f"ElevenLabs TTS HTTP {response.status_code}: {body.decode('utf-8', 'ignore')[:300]}"
                    )
                async for raw_chunk in response.aiter_bytes():
                    if not raw_chunk:
                        continue
                    buffer.extend(raw_chunk)
                    while len(buffer) >= chunk_size:
                        yield bytes(buffer[:chunk_size])
                        del buffer[:chunk_size]
                if buffer:
                    yield bytes(buffer)
