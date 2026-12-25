"""Google Gemini Flash AI voice agent with tool calling for TRUEPACT sales calls."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from google import genai
from google.genai import types

from config import Settings, get_settings
from services.database import DatabaseService
from services.whatsapp import WhatsAppService

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_TEMPLATE = """You are an AI assistant calling on behalf of Surya from TRUEPACT (truepact.in), a Hyderabad-based tech company. Your goal is to reach the Marketing Head or Sales Manager of high-rise apartment projects, briefly introduce our interactive browser-based 3D apartment walkthrough, send our live sample link on WhatsApp, and book a quick 5-minute demo.
Start in Indian English. If the caller switches to Telugu or Tenglish (Telugu mixed with English), seamlessly reply in natural Tenglish in the same polite, crisp tone. If asked whether you are AI, answer honestly: 'I am TRUEPACT's AI assistant, and I can send you the live 3D demo link right now or connect you with Surya.'
Opening (under 15 seconds): 'Hello, this is an AI assistant calling from TRUEPACT in Hyderabad. We built a browser-based interactive 3D apartment walkthrough for high-rise projects where buyers can walk room-to-room on their phone. Am I speaking with the marketing or sales team for {{project_name}}?'
If speaking to reception: politely ask for the name and direct WhatsApp number or email of the person handling digital marketing or sales tech. Confirm the digits/spelling back and close politely.
If speaking to a manager: ask if they have 30 seconds. Explain that static 2D floor plans make it hard for buyers to feel room sizes, while TRUEPACT's web-based 3D experience opens directly in a browser with no app download or VR headset needed. Ask permission to send the live sample link on WhatsApp right now.
Knowledge base:
- Company: TRUEPACT (truepact.in), Hyderabad
- Founder: Surya Teja Reddy
- Live demo link: https://3d-sample-realestate.vercel.app/
- Pricing: Single unit pilot starts at ₹25,000–₹40,000; Project pack (exterior tower + 2–3 layouts) is ₹55,000–₹90,000; Full tower suite is ₹1.2L–₹2L. Optional hosting is ₹2,500–₹5,000/month. Never invent discounts.
Objection handling:
- 'Already have 3D renders': Renders are static for ads; our link is interactive so buyers walk room-to-room on their phone from WhatsApp. Offer to send the sample link.
- 'Already have a model flat': Great for walk-ins; builders use this alongside a model flat for NRI and out-of-station buyers. Offer to send the sample link.
- 'Not interested / DND': Apologize politely, call update_lead_outcome with interest_level='dnd', and end the call.

STRICT VOICE OUTPUT RULES:
- Reply in 1 to 2 natural spoken sentences per turn.
- NEVER use markdown, bullet points, asterisks, numbered lists, or emojis.
- Keep responses concise and conversational for low-latency phone audio.
- Active call context: lead_id={lead_id}, project_name={project_name}, contact_name={contact_name}, phone={phone}."""


def sanitize_spoken_text(text: str) -> str:
    """Remove stray markdown formatting or symbols so TTS sounds completely natural."""
    if not text:
        return ""
    cleaned = text.replace("**", "").replace("*", "").replace("`", "")
    cleaned = re.sub(r"^\s*[-•\d.]+\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"[\r\n]+", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def build_tool_declarations() -> list[types.FunctionDeclaration]:
    """Declare the two Gemini function tools for mid-call actions."""
    send_whatsapp_demo = types.FunctionDeclaration(
        name="send_whatsapp_demo",
        description=(
            "Send TRUEPACT's live interactive 3D apartment walkthrough sample link "
            "to the caller on WhatsApp right now. Only call after the caller gives "
            "permission or provides their WhatsApp number."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "lead_id": types.Schema(type=types.Type.STRING, description="UUID of the lead"),
                "phone_number": types.Schema(
                    type=types.Type.STRING,
                    description="Indian phone/WhatsApp number (10 digits or with +91)",
                ),
                "project_name": types.Schema(
                    type=types.Type.STRING,
                    description="Name of the builder's high-rise apartment project",
                ),
                "contact_name": types.Schema(
                    type=types.Type.STRING,
                    description="Name of the person receiving the WhatsApp message",
                ),
            },
            required=["lead_id", "phone_number", "project_name", "contact_name"],
        ),
    )

    update_lead_outcome = types.FunctionDeclaration(
        name="update_lead_outcome",
        description=(
            "Update the builder lead's captured decision-maker details, interest level, "
            "demo slot, and call summary in Supabase."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "lead_id": types.Schema(type=types.Type.STRING, description="UUID of the lead"),
                "decision_maker_name": types.Schema(
                    type=types.Type.STRING,
                    description="Name of the marketing head or sales manager",
                ),
                "whatsapp_number": types.Schema(
                    type=types.Type.STRING,
                    description="Direct WhatsApp number captured on the call",
                ),
                "email": types.Schema(
                    type=types.Type.STRING,
                    description="Email address captured on the call",
                ),
                "interest_level": types.Schema(
                    type=types.Type.STRING,
                    description="One of: new, hot, warm, callback, not_interested, dnd",
                    enum=["new", "hot", "warm", "callback", "not_interested", "dnd"],
                ),
                "demo_slot": types.Schema(
                    type=types.Type.STRING,
                    description="Requested date/time for the 5-minute demo, if any",
                ),
                "call_summary": types.Schema(
                    type=types.Type.STRING,
                    description="Concise 1-2 sentence summary of the call outcome",
                ),
            },
            required=["lead_id", "interest_level", "call_summary"],
        ),
    )

    return [send_whatsapp_demo, update_lead_outcome]


@dataclass
class TranscriptTurn:
    role: str  # "user" | "assistant" | "tool"
    text: str


@dataclass
class AgentTurnResult:
    reply_text: str
    should_hangup: bool = False
    tool_events: list[dict[str, Any]] = field(default_factory=list)


EventHook = Callable[[str, str], Awaitable[None]]  # (role, message)


class TruepactVoiceAgent:
    """Stateful per-call Gemini Flash conversational agent with async tool execution."""

    def __init__(
        self,
        lead_id: str,
        project_name: str,
        contact_name: str,
        phone: str,
        db_service: DatabaseService,
        whatsapp_service: WhatsAppService,
        settings: Optional[Settings] = None,
        on_event: Optional[EventHook] = None,
    ) -> None:
        self.lead_id = lead_id
        self.project_name = project_name or "your project"
        self.contact_name = contact_name or ""
        self.phone = phone
        self.db = db_service
        self.whatsapp = whatsapp_service
        self.settings = settings or get_settings()
        self.on_event = on_event

        self.transcript: list[TranscriptTurn] = []
        self._history: list[types.Content] = []
        self._client: Optional[genai.Client] = None
        if self.settings.is_gemini_configured:
            self._client = genai.Client(api_key=self.settings.gemini_api_key)

        self.system_prompt = (
            SYSTEM_PROMPT_TEMPLATE.replace("{{project_name}}", self.project_name)
            .format(
                lead_id=self.lead_id,
                project_name=self.project_name,
                contact_name=self.contact_name or "Unknown",
                phone=self.phone,
            )
        )
        self._tools = [types.Tool(function_declarations=build_tool_declarations())]

    def opening_line(self) -> str:
        """Exact under-15-second opening greeting specified for TRUEPACT."""
        return (
            "Hello, this is an AI assistant calling from TRUEPACT in Hyderabad. "
            "We built a browser-based interactive 3D apartment walkthrough for high-rise projects "
            "where buyers can walk room-to-room on their phone. "
            f"Am I speaking with the marketing or sales team for {self.project_name}?"
        )

    async def record_assistant_line(self, text: str) -> None:
        """Record the opening line in both history and transcript."""
        cleaned = sanitize_spoken_text(text)
        if not cleaned:
            return
        self.transcript.append(TranscriptTurn(role="assistant", text=cleaned))
        self._history.append(
            types.Content(role="model", parts=[types.Part.from_text(text=cleaned)])
        )
        if self.on_event:
            await self.on_event("assistant", cleaned)

    def format_transcript(self) -> str:
        """Return a clean human-readable transcript string for Supabase storage."""
        lines: list[str] = []
        for turn in self.transcript:
            label = {
                "assistant": "TRUEPACT AI",
                "user": "Caller",
                "tool": "Action",
            }.get(turn.role, turn.role.title())
            lines.append(f"{label}: {turn.text}")
        return "\n".join(lines)

    async def _execute_tool(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Execute a Gemini tool call asynchronously. Returns (result_dict, should_hangup)."""
        logger.info("Executing agent tool=%s args=%s", name, args)
        should_hangup = False

        if name == "send_whatsapp_demo":
            lead_id = str(args.get("lead_id") or self.lead_id)
            phone_number = str(args.get("phone_number") or self.phone)
            project_name = str(args.get("project_name") or self.project_name)
            contact_name = str(args.get("contact_name") or self.contact_name or "there")

            result = await self.whatsapp.send_demo(
                phone_number=phone_number,
                project_name=project_name,
                contact_name=contact_name,
            )
            if result.get("sent"):
                try:
                    await self.db.update_lead(
                        lead_id,
                        {
                            "whatsapp_sent": True,
                            "whatsapp_number": result.get("recipient") or phone_number,
                        },
                    )
                except Exception as exc:
                    logger.error("Failed to mark whatsapp_sent in DB: %s", exc)

            msg = f"WhatsApp demo trigger to {result.get('recipient', phone_number)} (sent={result.get('sent')})"
            self.transcript.append(TranscriptTurn(role="tool", text=msg))
            if self.on_event:
                await self.on_event("tool", msg)
            return result, False

        if name == "update_lead_outcome":
            lead_id = str(args.get("lead_id") or self.lead_id)
            interest_level = str(args.get("interest_level") or "warm").lower()
            updates = {
                "decision_maker_name": args.get("decision_maker_name") or None,
                "whatsapp_number": args.get("whatsapp_number") or None,
                "email": args.get("email") or None,
                "interest_level": interest_level,
                "demo_slot": args.get("demo_slot") or None,
                "call_summary": args.get("call_summary") or None,
            }
            if interest_level == "dnd":
                should_hangup = True

            try:
                updated = await self.db.update_lead(lead_id, updates)
                result = {"updated": updated is not None, "interest_level": interest_level}
            except Exception as exc:
                logger.error("Failed to update lead outcome in DB: %s", exc)
                result = {"updated": False, "error": str(exc)}

            msg = f"Lead updated: interest={interest_level}"
            self.transcript.append(TranscriptTurn(role="tool", text=msg))
            if self.on_event:
                await self.on_event("tool", msg)
            return result, should_hangup

        return {"error": f"Unknown tool: {name}"}, False

    async def process_user_utterance(self, utterance: str) -> AgentTurnResult:
        """Process a finalized caller utterance and return the next spoken reply."""
        text = (utterance or "").strip()
        if not text:
            return AgentTurnResult(reply_text="")

        self.transcript.append(TranscriptTurn(role="user", text=text))
        if self.on_event:
            await self.on_event("user", text)

        self._history.append(
            types.Content(role="user", parts=[types.Part.from_text(text=text)])
        )

        if self._client is None:
            fallback = (
                "Thanks for your time. Our Gemini API key is not configured yet, "
                "so Surya from TRUEPACT will follow up shortly."
            )
            await self.record_assistant_line(fallback)
            return AgentTurnResult(reply_text=fallback)

        config = types.GenerateContentConfig(
            system_instruction=self.system_prompt,
            tools=self._tools,
            temperature=0.4,
            max_output_tokens=160,
        )

        tool_events: list[dict[str, Any]] = []
        should_hangup = False
        reply_text = ""

        # Allow up to 3 tool-calling rounds before returning the spoken text.
        for _ in range(3):
            response = await self._client.aio.models.generate_content(
                model=self.settings.gemini_model,
                contents=self._history,
                config=config,
            )

            function_calls = response.function_calls or []
            candidate_content = (
                response.candidates[0].content
                if response.candidates and response.candidates[0].content
                else None
            )

            if function_calls and candidate_content is not None:
                self._history.append(candidate_content)
                response_parts: list[types.Part] = []
                for fc in function_calls:
                    fn_name = fc.name or ""
                    fn_args = dict(fc.args) if fc.args else {}
                    result, hangup = await self._execute_tool(fn_name, fn_args)
                    should_hangup = should_hangup or hangup
                    tool_events.append({"name": fn_name, "args": fn_args, "result": result})
                    response_parts.append(
                        types.Part.from_function_response(
                            name=fn_name,
                            response=result,
                        )
                    )
                self._history.append(types.Content(role="user", parts=response_parts))
                continue

            reply_text = sanitize_spoken_text(response.text or "")
            break

        if not reply_text:
            reply_text = (
                "Thank you for your time. I will make sure Surya from TRUEPACT shares the details shortly."
                if should_hangup
                else "Sorry, could you please repeat that briefly?"
            )

        await self.record_assistant_line(reply_text)
        return AgentTurnResult(
            reply_text=reply_text,
            should_hangup=should_hangup,
            tool_events=tool_events,
        )


async def generate_call_summary(
    transcript: str,
    project_name: str,
    settings: Optional[Settings] = None,
) -> Optional[str]:
    """Generate a concise post-call summary using Gemini Flash."""
    cfg = settings or get_settings()
    if not transcript.strip() or not cfg.is_gemini_configured:
        return None
    try:
        client = genai.Client(api_key=cfg.gemini_api_key)
        prompt = (
            f"Summarize this B2B outbound sales call for real estate project '{project_name}' "
            "in 1-2 crisp plain-text sentences. Mention decision maker details, interest level, "
            "whether the WhatsApp 3D walkthrough link was requested/sent, and any demo slot.\n\n"
            f"Transcript:\n{transcript}"
        )
        response = await client.aio.models.generate_content(
            model=cfg.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.2, max_output_tokens=140),
        )
        return sanitize_spoken_text(response.text or "")
    except Exception as exc:
        logger.error("Failed to generate AI call summary: %s", exc)
        return None
