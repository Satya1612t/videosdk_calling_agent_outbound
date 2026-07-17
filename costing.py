# costing.py - per-call usage tracking (real TTS chars + LLM tokens) and
# posting those numbers to n8n's cost-tracking pipeline, so it can use exact
# usage instead of a duration-based estimate. Also generates a short
# call-summary (for the Leads sheet's `remarks` column) from the SDK's own
# chat_context - no separate transcript-storage mechanism needed.
import logging
import os

import aiohttp
from anthropic import AsyncAnthropic
from videosdk.agents.event_bus import global_event_emitter
from videosdk.agents.llm.chat_context import ChatRole

# The n8n workflow ("VideoSDK - Agent Call Metrics") that receives real
# per-call TTS/LLM usage from this agent and upserts it into a Data Table,
# keyed by roomId, for the cost-tracking webhook workflow to pick up.
N8N_AGENT_METRICS_URL = os.getenv(
    "N8N_AGENT_METRICS_WEBHOOK_URL",
    "https://n8n.bytebustertech.co.in/webhook/agent-call-metrics",
)


class UsageTracker:
    """Accumulates real per-call TTS/LLM usage as it happens.

    Reading collector.turns directly in on_exit doesn't work:
    AgentSession.close() calls finalize_session() (which wipes the SDK's
    turn history) before calling agent.on_exit(). Subscribing to the
    TURN_METRICS_ADDED event instead works because it fires in real time as
    each turn completes, well before that wipe.
    """

    def __init__(self) -> None:
        self.tts_characters = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        # Added: last language detected this call (see language_detection.py),
        # so it can be reported alongside usage for the merged Leads-sheet row.
        self.language = None
        global_event_emitter.on("TURN_METRICS_ADDED", self._on_turn_metrics)

    def _on_turn_metrics(self, event: dict) -> None:
        metrics = event.get("metrics") or {}
        self.tts_characters += metrics.get("ttsCharacters") or 0
        self.prompt_tokens += metrics.get("promptTokens") or 0
        self.completion_tokens += metrics.get("completionTokens") or 0
        self.total_tokens += metrics.get("totalTokens") or 0

    def set_language(self, lang: str) -> None:
        """Record the most recently detected spoken language this call."""
        self.language = lang

    def stop(self) -> None:
        """Unsubscribe once the call has ended - call from on_exit."""
        global_event_emitter.off("TURN_METRICS_ADDED", self._on_turn_metrics)


async def summarize_conversation(chat_context) -> str:
    """One-shot Claude Haiku call that turns this call's chat_context into a
    1-2 sentence note suitable for a CRM `remarks` field. Returns "" on any
    error or if there was no real conversation (e.g. call never answered) -
    callers should treat an empty string as "nothing to write".
    """
    def _text(content) -> str:
        # ChatMessage.content is Union[str, List[Union[str, ImageContent]]] -
        # the SDK stores real conversation turns as a list of str chunks, not
        # a bare str, so both shapes need to be handled here.
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return " ".join(c.strip() for c in content if isinstance(c, str) and c.strip())
        return ""

    turns = []
    for m in chat_context.messages():
        if m.role not in (ChatRole.USER, ChatRole.ASSISTANT):
            continue
        text = _text(m.content)
        if text:
            turns.append((m.role, text))
    if not turns:
        return ""

    transcript = "\n".join(
        f"{'Caller' if role == ChatRole.USER else 'Agent'}: {text}" for role, text in turns
    )

    try:
        client = AsyncAnthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        resp = await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=80,
            messages=[{
                "role": "user",
                "content": (
                    "Summarize this phone call transcript in one short sentence "
                    "for a CRM remarks field - focus on outcome and interest "
                    "level, not a blow-by-blow recap. Transcript:\n\n" + transcript
                ),
            }],
        )
        return resp.content[0].text.strip() if resp.content else ""
    except Exception as e:
        logging.warning(f"Call summarization failed: {e}")
        return ""


async def post_usage_metrics(room_id: str, tracker: UsageTracker, summary: str = "") -> None:
    """Send this call's real usage to n8n so the cost-tracking webhook can
    use it instead of its duration-based estimate. Keyed by roomId, since
    that's present both here (via JobContext) and in the VideoSDK
    call-hangup webhook payload n8n receives separately."""
    payload = {
        "roomId": room_id,
        "ttsCharacters": tracker.tts_characters,
        "llmPromptTokens": tracker.prompt_tokens,
        "llmCompletionTokens": tracker.completion_tokens,
        "llmTotalTokens": tracker.total_tokens,
        "language": tracker.language,
        "summary": summary,
    }
    try:
        async with aiohttp.ClientSession() as http:
            async with http.post(N8N_AGENT_METRICS_URL, json=payload, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                logging.info(f"Posted usage metrics to n8n for room {room_id} (status {resp.status})")
    except Exception as e:
        # Non-fatal: n8n falls back to its own duration-based estimate if this never arrives.
        logging.warning(f"Failed to POST usage metrics to n8n: {e}")
