"""Async WhatsApp demo sender compatible with Meta Cloud API, Interakt, and Wati."""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

import httpx

from config import Settings, get_settings

logger = logging.getLogger(__name__)

DEMO_URL = "https://3d-sample-realestate.vercel.app/"


def clean_indian_whatsapp_number(raw_number: str) -> str:
    """Clean phone number and ensure 10-digit Indian numbers are prefixed with '91'."""
    digits = re.sub(r"\D", "", raw_number or "")
    if not digits:
        raise ValueError("Phone number is empty or contains no digits.")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"91{digits}"
    if len(digits) >= 11:
        return digits
    raise ValueError(f"Invalid Indian phone number: {raw_number!r}")


def build_demo_message(project_name: str, contact_name: Optional[str] = None) -> str:
    """Compose the exact TRUEPACT 3D walkthrough WhatsApp message."""
    safe_contact = (contact_name or "there").strip() or "there"
    safe_project = (project_name or "your project").strip() or "your project"
    return (
        f"Hi {safe_contact}, Surya here from TRUEPACT (Hyderabad).\n\n"
        f"Here is the live interactive 3D apartment walkthrough we mentioned for {safe_project}—"
        f"buyers can move room-to-room directly in their browser (no app or VR headset needed):\n"
        f"{DEMO_URL}\n\n"
        f"Pilot pricing starts at ₹25,000–₹40,000 for a single unit layout. "
        f"Reply with your 2D floor plan PDF if you'd like an exact quote!\n"
        f"— truepact.in"
    )


class WhatsAppService:
    """Sends the live 3D walkthrough link over WhatsApp mid-call or post-call."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    def _build_request(
        self, recipient: str, message: str, contact_name: str, project_name: str
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        """Build URL, headers, and JSON body for the configured WhatsApp provider."""
        provider = self.settings.whatsapp_provider
        url = self.settings.whatsapp_api_url
        token = self.settings.whatsapp_api_token

        if provider == "meta":
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient,
                "type": "text",
                "text": {"preview_url": True, "body": message},
            }
            return url, headers, payload

        if provider == "interakt":
            headers = {
                "Authorization": f"Basic {token}",
                "Content-Type": "application/json",
            }
            payload = {
                "countryCode": "+91" if recipient.startswith("91") else "",
                "phoneNumber": recipient[2:] if recipient.startswith("91") and len(recipient) == 12 else recipient,
                "type": "Text",
                "data": {"message": message},
            }
            return url, headers, payload

        if provider == "wati":
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            separator = "&" if "?" in url else "?"
            target_url = f"{url}{separator}whatsappNumber={recipient}"
            payload = {"messageText": message}
            return target_url, headers, payload

        # Generic webhook adapter
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        payload = {
            "to": recipient,
            "contact_name": contact_name,
            "project_name": project_name,
            "message": message,
            "demo_url": DEMO_URL,
        }
        return url, headers, payload

    async def send_demo(
        self,
        phone_number: str,
        project_name: str,
        contact_name: Optional[str] = None,
    ) -> dict[str, Any]:
        """Normalize the phone number and send the 3D walkthrough link asynchronously."""
        recipient = clean_indian_whatsapp_number(phone_number)
        safe_contact = (contact_name or "there").strip() or "there"
        message = build_demo_message(project_name=project_name, contact_name=safe_contact)

        if not self.settings.is_whatsapp_configured:
            logger.warning(
                "WhatsApp API not configured; skipping live send to %s for project=%s",
                recipient,
                project_name,
            )
            return {
                "sent": False,
                "simulated": True,
                "recipient": recipient,
                "provider": self.settings.whatsapp_provider,
                "message": "WhatsApp API credentials not configured in backend/.env.",
                "preview": message,
            }

        url, headers, payload = self._build_request(
            recipient=recipient,
            message=message,
            contact_name=safe_contact,
            project_name=project_name,
        )

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                body = response.json() if response.content else {}
            logger.info(
                "WhatsApp demo sent via %s to %s (project=%s)",
                self.settings.whatsapp_provider,
                recipient,
                project_name,
            )
            return {
                "sent": True,
                "simulated": False,
                "recipient": recipient,
                "provider": self.settings.whatsapp_provider,
                "response": body,
            }
        except httpx.HTTPStatusError as exc:
            logger.error(
                "WhatsApp HTTP %s error sending to %s: %s",
                exc.response.status_code,
                recipient,
                exc.response.text,
            )
            return {
                "sent": False,
                "simulated": False,
                "recipient": recipient,
                "provider": self.settings.whatsapp_provider,
                "error": f"HTTP {exc.response.status_code}: {exc.response.text[:300]}",
            }
        except Exception as exc:
            logger.error("WhatsApp delivery error to %s: %s", recipient, exc)
            return {
                "sent": False,
                "simulated": False,
                "recipient": recipient,
                "provider": self.settings.whatsapp_provider,
                "error": str(exc),
            }
