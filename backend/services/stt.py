"""Live streaming STT client: Deepgram Nova-2 WebSocket with Sarvam AI fallback."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Optional
from urllib.parse import urlencode

import websockets

from config import Settings, get_settings

logger = logging.getLogger(__name__)

TranscriptCallback = Callable[[str, bool], Awaitable[None]]  # (text, is_final)
SpeechStartCallback = Callable[[], Awaitable[None]]


class DeepgramSTTClient:
    """Streams raw telephony audio to Deepgram Nova-2 over WebSocket."""

    def __init__(
        self,
        settings: Settings,
        encoding: str,
        sample_rate: int,
        on_transcript: TranscriptCallback,
        on_speech_started: Optional[SpeechStartCallback] = None,
    ) -> None:
        self.settings = settings
        self.encoding = encoding
        self.sample_rate = sample_rate
        self.on_transcript = on_transcript
        self.on_speech_started = on_speech_started
        self._ws: Optional[websockets.ClientConnection] = None
        self._listen_task: Optional[asyncio.Task[None]] = None
        self._closed = False
        self._utterance_buffer: list[str] = []

    def _build_url(self) -> str:
        params = urlencode(
            {
                "model": "nova-2",
                "encoding": self.encoding,
                "sample_rate": str(self.sample_rate),
                "channels": "1",
                "language": "en-IN",
                "smart_format": "true",
                "interim_results": "true",
                "vad_events": "true",
                "endpointing": "300",
                "utterance_end_ms": "1000",
            }
        )
        return f"wss://api.deepgram.com/v1/listen?{params}"

    async def connect(self) -> None:
        if not self.settings.is_deepgram_configured:
            raise RuntimeError("DEEPGRAM_API_KEY is not configured.")
        url = self._build_url()
        headers = {"Authorization": f"Token {self.settings.deepgram_api_key}"}
        self._ws = await websockets.connect(url, additional_headers=headers, ping_interval=20)
        self._listen_task = asyncio.create_task(self._receive_loop())
        logger.info(
            "Connected to Deepgram Nova-2 STT (%s, %d Hz)", self.encoding, self.sample_rate
        )

    async def send_audio(self, chunk: bytes) -> None:
        if self._ws is None or self._closed or not chunk:
            return
        try:
            await self._ws.send(chunk)
        except Exception as exc:
            logger.debug("Deepgram send_audio failed: %s", exc)

    async def _receive_loop(self) -> None:
        assert self._ws is not None
        try:
            async for message in self._ws:
                if self._closed:
                    break
                if isinstance(message, bytes):
                    continue
                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    continue

                msg_type = data.get("type")
                if msg_type == "SpeechStarted":
                    if self.on_speech_started:
                        await self.on_speech_started()
                    continue

                if msg_type == "UtteranceEnd":
                    if self._utterance_buffer:
                        combined = " ".join(self._utterance_buffer).strip()
                        self._utterance_buffer.clear()
                        if combined:
                            await self.on_transcript(combined, True)
                    continue

                if msg_type != "Results":
                    continue

                alternatives = (data.get("channel") or {}).get("alternatives") or []
                if not alternatives:
                    continue
                transcript = (alternatives[0].get("transcript") or "").strip()
                if not transcript:
                    continue

                is_final = bool(data.get("is_final"))
                speech_final = bool(data.get("speech_final"))

                if is_final:
                    self._utterance_buffer.append(transcript)
                    if speech_final:
                        combined = " ".join(self._utterance_buffer).strip()
                        self._utterance_buffer.clear()
                        if combined:
                            await self.on_transcript(combined, True)
                else:
                    # Interim hypothesis triggers barge-in immediately if caller talks over bot
                    if self.on_speech_started:
                        await self.on_speech_started()
                    await self.on_transcript(transcript, False)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self._closed:
                logger.warning("Deepgram receive loop ended: %s", exc)

    async def close(self) -> None:
        self._closed = True
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "CloseStream"}))
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._listen_task is not None:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except (asyncio.CancelledError, Exception):
                pass
            self._listen_task = None


class SarvamSTTClient:
    """Fallback streaming STT client using Sarvam AI (strong Telugu/Tenglish/en-IN support)."""

    def __init__(
        self,
        settings: Settings,
        encoding: str,
        sample_rate: int,
        on_transcript: TranscriptCallback,
        on_speech_started: Optional[SpeechStartCallback] = None,
    ) -> None:
        self.settings = settings
        self.encoding = encoding
        self.sample_rate = sample_rate
        self.on_transcript = on_transcript
        self.on_speech_started = on_speech_started
        self._ws: Optional[websockets.ClientConnection] = None
        self._listen_task: Optional[asyncio.Task[None]] = None
        self._closed = False

    def _build_url(self) -> str:
        params = urlencode(
            {
                "language_code": self.settings.sarvam_language_code or "en-IN",
                "sample_rate": str(self.sample_rate),
            }
        )
        return f"wss://api.sarvam.ai/speech-to-text-realtime/ws?{params}"

    async def connect(self) -> None:
        if not self.settings.is_sarvam_configured:
            raise RuntimeError("SARVAM_API_KEY is not configured.")
        headers = {"Api-Subscription-Key": self.settings.sarvam_api_key}
        self._ws = await websockets.connect(
            self._build_url(), additional_headers=headers, ping_interval=20
        )
        self._listen_task = asyncio.create_task(self._receive_loop())
        logger.info("Connected to Sarvam AI realtime STT (%d Hz)", self.sample_rate)

    async def send_audio(self, chunk: bytes) -> None:
        if self._ws is None or self._closed or not chunk:
            return
        payload = {
            "type": "audio_input",
            "audio": base64.b64encode(chunk).decode("ascii"),
            "encoding": "linear16" if self.encoding == "linear16" else "mulaw",
            "sample_rate": self.sample_rate,
        }
        try:
            await self._ws.send(json.dumps(payload))
        except Exception as exc:
            logger.debug("Sarvam send_audio failed: %s", exc)

    async def _receive_loop(self) -> None:
        assert self._ws is not None
        try:
            async for message in self._ws:
                if self._closed or isinstance(message, bytes):
                    continue
                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    continue

                transcript = (
                    data.get("transcript")
                    or (data.get("data") or {}).get("transcript")
                    or ""
                ).strip()
                if not transcript:
                    continue

                event_type = str(data.get("type") or data.get("event") or "").lower()
                is_final = "final" in event_type or bool(data.get("is_final"))
                if not is_final and self.on_speech_started:
                    await self.on_speech_started()
                await self.on_transcript(transcript, is_final)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self._closed:
                logger.warning("Sarvam STT receive loop ended: %s", exc)

    async def close(self) -> None:
        self._closed = True
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._listen_task is not None:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except (asyncio.CancelledError, Exception):
                pass
            self._listen_task = None


class StreamingSTTClient:
    """Unified STT wrapper: uses Deepgram Nova-2 by default with Sarvam AI fallback."""

    def __init__(
        self,
        encoding: str,
        sample_rate: int,
        on_transcript: TranscriptCallback,
        on_speech_started: Optional[SpeechStartCallback] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.encoding = encoding
        self.sample_rate = sample_rate
        self.on_transcript = on_transcript
        self.on_speech_started = on_speech_started
        self._delegate: Optional[DeepgramSTTClient | SarvamSTTClient] = None
        self.active_provider: str = "none"

    async def connect(self) -> str:
        """Connect to primary STT provider and automatically fall back if unavailable."""
        order = (
            ["sarvam", "deepgram"]
            if self.settings.stt_provider == "sarvam"
            else ["deepgram", "sarvam"]
        )
        errors: list[str] = []

        for provider in order:
            try:
                if provider == "deepgram" and self.settings.is_deepgram_configured:
                    client = DeepgramSTTClient(
                        settings=self.settings,
                        encoding=self.encoding,
                        sample_rate=self.sample_rate,
                        on_transcript=self.on_transcript,
                        on_speech_started=self.on_speech_started,
                    )
                    await client.connect()
                    self._delegate = client
                    self.active_provider = "deepgram"
                    return self.active_provider

                if provider == "sarvam" and self.settings.is_sarvam_configured:
                    client = SarvamSTTClient(
                        settings=self.settings,
                        encoding=self.encoding,
                        sample_rate=self.sample_rate,
                        on_transcript=self.on_transcript,
                        on_speech_started=self.on_speech_started,
                    )
                    await client.connect()
                    self._delegate = client
                    self.active_provider = "sarvam"
                    return self.active_provider
            except Exception as exc:
                logger.warning("STT provider %s failed to connect: %s", provider, exc)
                errors.append(f"{provider}: {exc}")

        logger.error("No STT provider could be initialized. Errors=%s", errors)
        self.active_provider = "unavailable"
        return self.active_provider

    async def send_audio(self, chunk: bytes) -> None:
        if self._delegate is not None:
            await self._delegate.send_audio(chunk)

    async def close(self) -> None:
        if self._delegate is not None:
            await self._delegate.close()
            self._delegate = None
