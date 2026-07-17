# agent.py - self-hosted SIP voice agent, built on the VideoSDK Agents SDK.
#
# Pipeline: Sarvam AI STT (auto language detection) -> Anthropic Claude Haiku
# LLM -> Sarvam AI TTS -> Silero VAD for turn-taking.
# Deployed via the VideoSDK Agent Cloud CLI - see "videosdk cli command.md".
#
# Related modules: language_detection.py (STT/TTS language switching),
# util.py (lead lookup helpers), costing.py (per-call usage tracking + n8n
# cost-pipeline reporting), prompts.py (system prompt + opening instructions).
import asyncio
import logging
import os

from dotenv import load_dotenv

from videosdk.agents import (
    Agent, AgentSession, EOUConfig, JobContext, Options,
    Pipeline, RoomOptions, WorkerJob,
)
from videosdk.agents.job import get_current_job_context
from videosdk.plugins.anthropic import AnthropicLLM
from videosdk.plugins.sarvamai import SarvamAISTT, SarvamAITTS
from videosdk.plugins.silero import SileroVAD

import costing
import prompts
import util
from language_detection import (
    DEFAULT_TTS_LANGUAGE,
    make_language_switch_callback,
    wrap_stt_language_detection,
)

load_dotenv()
# Millisecond timestamps on every log line, to correlate SIP
# answer/audio-ready/greeting timing precisely when debugging intermittent
# "clean synthesis logs, but caller hears nothing" reports.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s.%(msecs)03d %(levelname)s:%(name)s:%(message)s",
    datefmt="%H:%M:%S",
)

# Quiet known-harmless teardown / ICE noise so real issues stand out.
logging.getLogger("aioice").setLevel(logging.WARNING)
logging.getLogger("vsaiortc.rtcrtpsender").setLevel(logging.ERROR)

# Must match the Agent ID configured on the VideoSDK routing rule for this agent.
AGENT_ID = os.getenv("VIDEOSDK_AGENT_ID", "TestAgent")


class HelloAgent(Agent):
    def __init__(self, direction: str = "outbound"):
        # Static instructions, set once before the call connects - see
        # prompts.build_system_prompt for the language rules and the
        # inbound/outbound call-opening shape. Per-call specifics (caller
        # name, lead context) aren't known yet at this point; they're added
        # later via session.reply() in _greet_once, once the call connects.
        super().__init__(instructions=prompts.build_system_prompt(direction))
        self.direction = direction
        self._greeted = False
        self._usage = costing.UsageTracker()

    async def _greet_once(self, source: str) -> None:
        # Fire the opening line exactly once, whichever path (on_enter or
        # on_speech_in) wins the race.
        if self._greeted:
            return
        self._greeted = True
        logging.info(f"Greeting via: {source}")

        # Look up the callee's phone number and any matching Leads-sheet row,
        # so the opening line can confirm identity and mention real lead
        # context (see prompts.build_opening_instructions).
        caller_name = None
        lead_context = None
        job_ctx = get_current_job_context()
        room = getattr(job_ctx, "room", None)
        room_id = getattr(room, "meeting_id", None)
        if room_id:
            call_info = await util.fetch_call_info(room_id)
            if call_info:
                phone = call_info.get("to") if self.direction == "outbound" else call_info.get("from")
                if phone:
                    lead = await util.lookup_lead_by_phone(phone)
                    if lead:
                        caller_name = lead.get("name") or None
                        lead_context = util.build_lead_context(lead)

        opening_instructions = prompts.build_opening_instructions(
            self.direction, caller_name=caller_name, lead_context=lead_context
        )
        # session.reply() (not session.say()) so the opening line runs through
        # the normal LLM+TTS turn machinery: it's counted by the usage
        # tracker, and its wording can vary per lead instead of being a fixed
        # string.
        await self.session.reply(instructions=opening_instructions)

    async def on_enter(self) -> None:
        # Plays when the SIP audio-ready gate releases normally.
        await self._greet_once("on_enter")

    def on_speech_in(self, data: dict) -> None:
        # Sync hook fired on user speech DETECTION (VAD layer), independent of
        # STT finalizing a transcript. Covers the case where the SDK's
        # on_enter gate (waiting for the SIP audio stream to be ready) loses
        # its race and never fires: greet on the caller's first detected speech.
        if not self._greeted:
            asyncio.create_task(self._greet_once("on_speech_in"))

    async def on_exit(self) -> None:
        self._usage.stop()

        # Added: one-shot Claude summary of this call's chat_context, for the
        # Leads sheet's `remarks` column - chat_context is still populated
        # here (it's only cleared later, in Agent.cleanup(), which runs after
        # on_exit per the SDK's own teardown order).
        summary = await costing.summarize_conversation(self.chat_context)

        logging.info(
            "Call ended | CALL_USAGE_METRICS "
            f"ttsCharacters={self._usage.tts_characters} "
            f"llmPromptTokens={self._usage.prompt_tokens} "
            f"llmCompletionTokens={self._usage.completion_tokens} "
            f"llmTotalTokens={self._usage.total_tokens} "
            f"language={self._usage.language} "
            f"summary={summary!r}"
        )

        job_ctx = get_current_job_context()
        room = getattr(job_ctx, "room", None)
        room_id = getattr(room, "meeting_id", None)
        if room_id:
            await costing.post_usage_metrics(room_id, self._usage, summary=summary)
        else:
            logging.warning("No roomId available; skipping usage-metrics POST to n8n")


async def start_session(context: JobContext):
    agent = HelloAgent()

    # Sarvam saaras:v3 with language="unknown" auto-detects the spoken
    # language per utterance (docs.sarvam.ai .../models/saaras), instead of
    # assuming a single fixed language.
    stt = SarvamAISTT(
        api_key=os.getenv("SARVAMAI_API_KEY"),
        model="saaras:v3",
        language="unknown",
    )

    # Sole TTS provider (ElevenLabs fallback removed). `.language` is switched
    # at runtime once we know what the caller is speaking (see
    # language_detection.py).
    #
    # NOTE: do not set min_buffer_size below the SDK default (50) - a value of
    # 20 reproduced "Sarvam WebSocket error: Input parameters has to be a
    # valid dictionary" -> "Cannot write to closing transport" on 2/2 live
    # test calls (config rejected, connection torn down -> total silence on
    # the call, since there was no fallback to catch it). Root cause not
    # investigated further; don't lower this without re-testing carefully.
    sarvam_tts = SarvamAITTS(
        api_key=os.getenv("SARVAMAI_API_KEY"),
        model="bulbul:v3",
        speaker="shubh",
        language=DEFAULT_TTS_LANGUAGE,
    )

    # Compose the TTS-language-switch callback with recording the detected
    # language onto this call's usage tracker, so it can be reported to n8n
    # alongside TTS chars / LLM tokens (see costing.py, agent._usage).
    switch_tts_language = make_language_switch_callback(sarvam_tts)

    def _on_language_detected(lang: str) -> None:
        switch_tts_language(lang)
        agent._usage.set_language(lang)

    wrap_stt_language_detection(stt, _on_language_detected)

    pipeline = Pipeline(
        # SDK default is (0.5, 0.8)s - shortened to cut turn-taking latency.
        eou_config=EOUConfig(min_max_speech_wait_timeout=(0.3, 0.5)),
        stt=stt,
        llm=AnthropicLLM(
            model="claude-haiku-4-5-20251001",
            max_tokens=100,
        ),
        tts=sarvam_tts,
        # SDK default min_silence_duration is 0.4s - shortened to cut latency.
        vad=SileroVAD(min_silence_duration=0.25),
    )
    session = AgentSession(agent=agent, pipeline=pipeline)

    # SDK owns connect, wait-for-participant, signal handling, clean teardown.
    await session.start(wait_for_participant=True, run_until_shutdown=True)


def make_context() -> JobContext:
    return JobContext(room_options=RoomOptions(playground=False))


if __name__ == "__main__":
    options = Options(
        agent_id=AGENT_ID,        # must match routing rule Agent ID
        auth_token=os.getenv("VIDEOSDK_AUTH_TOKEN"),
        register=True,            # required for telephony dispatch
        max_processes=5,          # concurrent calls
    )
    job = WorkerJob(
        entrypoint=start_session,
        jobctx=make_context,
        options=options,
    )
    job.start()
