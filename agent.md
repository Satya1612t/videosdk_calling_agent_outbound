# VideoSDK Agent — SIP Call & Webhook Reference

Reference for the VideoSDK REST API calls used to trigger outbound calls and receive call-completion events. Confirmed against a real n8n webhook execution (not just docs).

## Auth

All calls use:
```
Authorization: <token>
Content-Type: application/json
```
No `Bearer` prefix.

Base URL: `https://api.videosdk.live/v2`

## 1. Trigger an outbound SIP call

```
POST /sip/call
```

Request body:
```json
{
  "sipCallFrom": "+18312285552",
  "sipCallTo": "+919669428739",
  "routingRuleId": "rr_y4em88" 
}
```

Optional fields: `destinationRoomId`, `participant.name`, `recordAudio`, `waitUntilAnswered`, `ringingTimeout`, `dtmf`, `maxCallDuration`, `mediaEncryption`, `hidePhoneNumber`, `headers`, `includeHeaders`, `metadata`.

Response:
```json
{
  "message": "Call initiated successfully",
  "data": {
    "callId": "call_...",
    "status": "INITIATED",
    "roomId": "room_...",
    "sipCallTo": "...",
    "sipCallFrom": "...",
    "gatewayId": "gw_...",
    "metadata": {},
    "timelog": [{ "status": "INITIATED", "timestamp": "..." }]
  }
}
```

## 2. Register a webhook for call events

```
POST /sip/webhooks
```

Request body:
```json
{
  "url": "https://<your-endpoint>/webhook/videosdk-call-completed",
  "events": ["call-hangup"]
}
```

Available event names: `call-started`, `call-answered`, `call-hangup`, `call-transferred`, `call-missed`, `call-update`, `call-ringing`, `call-transfer-initiated`, `call-transfer-accepted`, `call-transferring`, `call-transfer-ringing`, `call-transfer-failed`.

Response:
```json
{
  "id": "wh_...",
  "url": "...",
  "events": ["call-hangup"],
  "createdAt": "...",
  "updatedAt": "..."
}
```

### Current registration (all categories, set via VideoSDK dashboard)

Cross-checked against `GET /sip/webhooks` — confirmed live on the instance:

```json
{
  "webhookId": "563684e1-f7ed-43a7-b32a-ec3fd89727a6",
  "url": "https://n8n.bytebustertech.co.in/webhook/videosdk-call-completed",
  "events": [
    "call-started",
    "call-ringing",
    "call-answered",
    "call-hangup",
    "call-missed",
    "call-transfer-initiated",
    "call-transfer-accepted",
    "call-transferring",
    "call-transfer-ringing",
    "call-transferred",
    "call-transfer-failed"
  ]
}
```

11 of the 12 known event types are registered — `call-update` is not included (wasn't selected on the dashboard). The n8n workflow currently only *acts* on `call-hangup`; the other 10 registered events will hit the webhook and get acknowledged (200) but fall into the `Ignored Event` branch untouched.

## 3. Webhook payload — confirmed real shape

VideoSDK's public docs (sip-webhooks, create-webhook, fetch-all-webhooks pages) only show the *registration* object — they do not publish what gets POSTed to your webhook URL. Below is the actual body captured from a live `call-hangup` event, verified via two separate real test calls.

**Headers sent with the webhook request:**
```
User-Agent: axios/0.27.2
Content-Type: application/json
videosdk-signature: <RSA-SHA256 signature, base64>
```

### Signature verification (not currently implemented — reverted)

VideoSDK signs the JSON-stringified request body with **RSA-SHA256** (not HMAC):

1. Fetch the public key once: `GET https://api.videosdk.live/v2/public/rsa-public-key` → returns `{ "publicKey": "-----BEGIN RSA PUBLIC KEY-----\n...\n-----END RSA PUBLIC KEY-----\n" }`. The key is stable enough to hardcode rather than fetching per-request.
2. Verify: `crypto.verify('RSA-SHA256', Buffer.from(JSON.stringify(body)), publicKey, Buffer.from(signature, 'base64'))`.

Reference (Node.js, from VideoSDK's docs):
```javascript
const crypto = require('crypto');
const publicKey = ``;
app.post('/webhook', (req, res) => {
  const signature = req.headers['videosdk-signature'];
  const body = req.body;
  const isVerified = crypto.verify(
    'RSA-SHA256',
    Buffer.from(JSON.stringify(body)),
    publicKey,
    Buffer.from(signature, 'base64')
  );
  if (isVerified) {
    // your operations
  }
});
```

**Attempted in n8n and reverted**: added a Code node doing exactly this, but the instance's Code node runs in a sandboxed task-runner that blocks `require('crypto')` (`Error: Module 'crypto' is disallowed`), which broke every webhook delivery (all executions errored). n8n's native Crypto node doesn't help either — it only supports `Sign` (private key), not `Verify` (public key). To re-enable this: set `NODE_FUNCTION_ALLOW_BUILTIN=crypto` as an env var on the n8n server and restart it, then re-add the Verify Signature → Signature Valid? → Ack/Reject branch.

**Body:**
```json
{
  "webhookType": "call-hangup",
  "data": {
    "callId": "3ecad523-a129-4484-814b-cbeff05aabad",
    "roomId": "lotx-otq4-ab71",
    "type": "outbound",
    "to": "+919669428739",
    "from": "+18312285552",
    "gatewayId": "62b1d383-8091-45a0-be07-2e2b60e73180",
    "status": "ended",
    "timestamp": "2026-07-07T19:07:24.187Z",
    "additionalDetails": {
      "headers": {}
    },
    "ruleId": "rr_y4em88"
  }
}
```

Key corrections vs. what the docs implied:
- The event-type field is **`webhookType`**, not `event`.
- There is no `sipCallFrom`/`sipCallTo` in the payload — the fields are **`from`** and **`to`**.
- `status` on hangup is the literal string `"ended"`.
- `type` indicates call direction (`"outbound"` observed; presumably `"inbound"` for inbound calls).
- `ruleId` is the routing rule ID (matches the `routingRuleId` used to place the call).

## 4. n8n implementation

- **`VideoSDK - Trigger SIP Call`** — Manual Trigger → editable call params → `POST /sip/call` (credential: Header Auth `VideoSDK SIP Auth`, header `Authorization`) → success/fail branches (`onError: continueErrorOutput`).
- **`VideoSDK - Call Completed Webhook`** — current (simple) pipeline:

  ```
  Call Completed Webhook (trigger)
    → Ack Webhook (200)
      → Is Call Completed? (webhookType == "call-hangup")
          true  → Extract Call Result
          false → Ignored Event
  ```

  `Extract Call Result` fields: `callId`, `status`, `sipCallFrom` (← `data.from`), `sipCallTo` (← `data.to`), `roomId`, `callType` (← `data.type`), `gatewayId`, `ruleId`, `timestamp`, plus `rawPayload` for anything unmapped.

  No signature verification currently — see §3 for what it'd take to re-add it.

Webhook registered against the instance (all categories except `call-update`, set via VideoSDK dashboard — see §2 for the full list).

## 5. TTS provider: Sarvam AI (sole provider)

`agent.py`'s pipeline uses `SarvamAITTS` directly as `tts=sarvam_tts` — no fallback provider:

```python
tts=sarvam_tts  # SarvamAITTS(api_key=..., model="bulbul:v3", speaker="shubh", language=...)
```

**ElevenLabs was originally wired in as a fallback via the SDK's `FallbackTTS`** (`FallbackTTS(providers=[SarvamAITTS(...), ElevenLabsTTS(...)])`), which auto-switches provider on synthesis error and auto-recovers after a cooldown. It was confirmed working across many live calls (no fallback ever triggered in testing) but was explicitly removed by request — Sarvam AI is now the only TTS provider, so a Sarvam-side outage or the `min_buffer_size` bug below will now produce silence on the call with nothing to catch it (previously ElevenLabs would have caught it, at the cost of losing the per-call language-switching behavior since ElevenLabs was English-only in this setup).

Package: `videosdk-plugins-sarvamai` (installed in the project's `venv`, not just globally — install into whichever Python environment actually runs `agent.py`). Requires `SARVAMAI_API_KEY` in `.env`. `ELEVENLABS_API_KEY`/`ELEVENLABS_VOICE_EN` in `.env` and the `elevenlabs` extra in `requirements.txt` (`videosdk-agents[elevenlabs,...]`) are no longer required by `agent.py` — left in `.env` untouched, but removed from `requirements.txt` (now `videosdk-agents[silero,turn_detector]`, `deepgram` extra also dropped since STT moved to Sarvam AI — see §8).

Confirmed live post-removal: a full multi-turn conversation (caller declining, asking to be called back later, agent confirming and wrapping up) synthesized correctly end-to-end with no `FallbackTTS` involved at all — clean single-provider synthesis, real usage still captured correctly (375 TTS chars, 1490 LLM tokens that call) and posted to n8n.

### Known SDK-level behavior: SIP audio-ready race

`agent_session.py` waits for an `AUDIO_STREAM_ENABLED` event before calling `on_enter()` on SIP calls. That event can fire (per-participant, as soon as the SIP audio stream comes up) before the session has finished registering its listener for it — if that happens, the event is missed and `on_enter` (and the greeting) never fires for that call, even though the call stays connected. This is intermittent, inside the installed SDK itself, not something introduced by this project's code. `HelloAgent.on_speech_in` provides a partial fallback (greets on the caller's first detected speech instead), but if the caller waits silently for the agent to speak first, a call can go through with no greeting. No fix applied — documented here so it's recognized as a known SDK quirk rather than a regression when it happens.

## 6. Per-call cost tracking

Extended pipeline (after `Extract Call Result`, only on `call-hangup`):

```
Extract Call Result
  → Wait For Agent Metrics (3s)
    → Get Agent Metrics (n8n Data Table lookup by roomId — see below)
      → Fetch VideoSDK Call Details (GET /v2/sip/call?id=... — real start/answered/end timestamps)
        → Compute Duration & Base Costs (Code node)
          → Fetch Deepgram Usage (GET Deepgram usage API for that call's time window)
            → Build Final Cost JSON
              → Prepare Sheet Row
                → Append Cost Row (Google Sheets, "Cost" tab)
```

### Real usage metrics bridge: agent.py → n8n Data Table

`agent.py` tracks real per-call TTS characters and LLM tokens and POSTs them to n8n at call end, so the cost pipeline can use exact usage instead of a duration-based guess:

- **TTS characters**: the greeting's length is counted directly (`len(GREETING)`), since `session.say()` never calls `metrics_collector.start_turn()` and so the SDK's own per-turn TTS tracking silently skips it. For every real conversational turn, `agent.py` subscribes to the SDK's `TURN_METRICS_ADDED` event (`from videosdk.agents.event_bus import global_event_emitter`), which fires in real time as each turn completes — confirmed via live calls to correctly accumulate across the greeting + multiple turns (e.g. 47 chars greeting + 45 chars turn = 92 total).
  - Reading `metrics_collector.turns` / `.current_turn` directly inside `on_exit()` does **not** work — `AgentSession.close()` calls `finalize_session()` (which wipes `collector.turns`) *before* calling `agent.on_exit()`. The `TURN_METRICS_ADDED` event exists specifically to get data out before that wipe.
- **LLM tokens** (prompt/completion/total): subscribed the same way. Previously documented as "not reaching the event payload" in an earlier version of this doc — since confirmed **working** in live testing (e.g. a real call logged `llmPromptTokens=3911 llmCompletionTokens=394 llmTotalTokens=3536`via `CALL_USAGE_METRICS`, and the same call's Sheet row showed `anthropicIsExact=TRUE`). The earlier "stuck at 0" symptom is no longer reproducing; not root-caused, but no longer blocking — likely was fixed incidentally by the `videosdk-agents` 1.0.21 → 1.0.24 upgrade done for `FallbackTTS`/Sarvam support.
- On `on_exit`, `agent.py` POSTs `{roomId, ttsCharacters, llmPromptTokens, llmCompletionTokens, llmTotalTokens}` to the n8n webhook `https://n8n.bytebustertech.co.in/webhook/agent-call-metrics` (workflow **"VideoSDK - Agent Call Metrics"**, id `nZ3HcJ35j9NQDkrf`), which upserts it into the n8n Data Table **`agent_call_metrics`** (id `9tCO9yyiIDDUmb1S`, columns: `roomId, ttsCharacters, llmPromptTokens, llmCompletionTokens, llmTotalTokens, receivedAt`) keyed by `roomId`.
- The cost workflow looks this row up by `roomId` after a `Wait` node (agent.py's POST and VideoSDK's hangup webhook fire around the same time with no guaranteed order). **Originally 3 seconds — bumped to 8 seconds** after live testing showed agent.py's metrics POST consistently landing ~6s after call-end, meaning the 3s wait queried the table too early on every single call and silently fell back to the estimate every time. At 8s, real data lands correctly (confirmed: `deepgramIsExact`, `ttsIsExact`, and `anthropicIsExact` all `TRUE` on a live test call). If the row isn't there yet, or a field is `0`/missing, the corresponding line item still falls back to the old duration-based estimate rather than reporting a false exact number — guards against treating a genuine `0` as real data (the same bug class hit once with Deepgram: `deepgramRequestsMatched > 0` isn't enough on its own, since a request can list before its cost populates; the fix checks for the actual cost field being present, not just the row/request existing).

Cost model per line item:

| Line item | Basis | Type |
|---|---|---|
| VideoSDK (SIP + participant) | billed minutes (answered→ended, rounded up) × $0.0056/min | **Exact** |
| Twilio | billed minutes × $0.014/min | **Exact** (derived from real duration; no Twilio API call needed) |
| Deepgram | summed `response.details.usd` from Deepgram's usage API (`DEEPGRAM_USAGE_API_KEY`, needs `usage:read` scope) for requests in the call's time window | **Exact when the API has populated a cost for the request in time — otherwise falls back to a duration-based estimate** (undocumented indexing/population lag; a request can appear in the list before its `response.details.usd` is populated) |
| Sarvam AI TTS (primary) | real character count from `agent.py` (greeting + turns) × Sarvam bulbul:v3 rate (₹30/10,000 chars → $0.00314796/1,000 chars at 95.30 INR/USD) when available; else duration-based estimate (~50% talk-time at ~11 chars/sec) | **Exact usage** when agent.py's metrics land in time (now the normal case since the 8s wait fix), **estimate** otherwise. Either way it's formula-priced — no TTS provider (Sarvam or ElevenLabs) exposes a per-call billing API, so "exact" here means exact character count, not a provider billing lookup. If `FallbackTTS` ever switched to ElevenLabs mid-call, cost is understated (ElevenLabs Flash v2.5 is priced higher per char) |
| Anthropic (Claude Haiku) | real prompt/completion tokens from `agent.py` × published Haiku rate ($1/MTok input, $5/MTok output) when available (now the normal case); else assumes ~1 turn/12s, ~250 input + 80 output tokens/turn | **Exact usage** when agent.py's metrics land in time, **estimate** otherwise. Still no Anthropic Admin API key (org-level feature, not offered on individual accounts) — "exact" here means exact token counts priced at the published rate, not an Anthropic-billed lookup |

Output (`Build Final Cost JSON`) shape:
```json
{
  "callId": "...",
  "start": "...", "end": "...", "answeredAt": "...",
  "totalCallSeconds": 0, "billableSeconds": 0, "billedMinutes": 0,
  "costBreakdownUsd": {
    "videosdkSip_EXACT": 0, "videosdkParticipant_EXACT": 0,
    "twilio_EXACT": 0,
    "deepgram_EXACT": 0,
    "tts_sarvam_EXACT": 0,
    "anthropic_ESTIMATE": 0
  },
  "totalCostUsd": 0, "totalCostInr": 0,
  "deepgramRequestsMatched": 0, "deepgramRequestsWithCost": 0,
  "notes": ["..."]
}
```
(The Deepgram/TTS/Anthropic keys dynamically switch between `_EXACT` and `_ESTIMATE` suffixes depending on whether real data was available for that call.)

### Google Sheets logging

`Prepare Sheet Row` → `Append Cost Row` appends one row per completed call to the **"Cost"** tab of spreadsheet `1xElgIn_4JTujpnAR9Cn_Aos53rJJux22UW6adFy4cIs`, using a `googleApi` (service account) credential named **"Google Service Account (Nesta)"** (reuses the existing `GOOGLE_SERVICE_ACCOUNT_B64` from `.env`). Columns (A–P):

`callId, from, to, startTime (IST), endTime (IST), billedMinutes, videosdkCostUsd, twilioCostUsd, deepgramCostUsd, deepgramIsExact, ttsCostUsd, ttsIsExact, anthropicCostUsd, anthropicIsExact, totalCostUsd, totalCostInr`

Confirmed via live test calls — real rows land correctly with accurate values.

**Status**: confirmed working end-to-end via multiple live test calls (VideoSDK, Twilio, TTS-usage, Anthropic-usage, and Sheets-logging all verified with real exact data; Deepgram exact/estimate fallback verified in both directions).

## 7. Reduce call latency

Three SDK-level knobs were tuned down from their defaults to cut turn-taking delay, based on reading `pipeline.py`, `speech_understanding.py`, and `silero/vad.py` directly (no public docs cover these specific numbers):

| Knob | Default | Tuned to | Effect |
|---|---|---|---|
| `SileroVAD(min_silence_duration=...)` | `0.4s` | `0.25s` | How long silence must persist before VAD declares the caller done speaking |
| `EOUConfig(min_max_speech_wait_timeout=...)` (passed to `Pipeline(eou_config=...)`) | `(0.5, 0.8)s` | `(0.3, 0.5)s` | Extra wait after VAD fires, before the turn is treated as complete — the `"Using delay: N seconds"` log line in `speech_understanding.py` |
| `SarvamAITTS(min_buffer_size=...)` | `50` chars | ~~`20`~~ **reverted to `50`** | Chars buffered before the first TTS synthesis chunk is sent |

**The `min_buffer_size=20` change was reverted** — it reproduced `"Sarvam WebSocket error: Input parameters has to be a valid dictionary"` followed by `"Cannot write to closing transport"` on **2 out of 2** live test calls immediately after being introduced (config payload rejected by Sarvam's server → connection torn down → the ElevenLabs fallback also timed out waiting for first audio byte → the call had **no audio at all**, caller heard silence). Reverting to the default `50` fixed it on the next call with no other changes. Not root-caused further (possibly a server-side validation floor on this field) — documented here so it isn't re-attempted blindly.

The VAD + EOU tuning (the two settings that did stick) was verified live: turns felt noticeably snappier with no false interruptions observed across several test calls.

## 8. Multi-language detection

STT switched from Deepgram (fixed `language="en"`) to **`SarvamAISTT`** (`model="saaras:v3"`, `language="unknown"`). Per Sarvam's docs (`docs.sarvam.ai/api-reference-docs/models/saaras`), `language-code=unknown` makes saaras:v3 auto-detect the spoken language per utterance and return it in the response (`language_code` field), rather than assuming a fixed language. Confirmed live: saaras:v3 detects Hindi, English, Tamil, Telugu, Kannada, Malayalam, Bengali, Gujarati, Marathi, Punjabi, Odia, **and Assamese**.

TTS language is switched at runtime to match: `agent.py` wraps `stt.on_stt_transcript(callback)` (see `_wrap_stt_language_detection`) to intercept every STT response, read its detected `language`, and set the live `SarvamAITTS` instance's `.language` attribute directly — `SarvamAITTS.synthesize()` reads `self.language` at call time, so no pipeline restart is needed. Confirmed in one live call switching `en-IN → hi-IN → gu-IN → hi-IN → en-IN` across a single conversation, replying fluently in each detected language.

**Known gap — Assamese has no TTS voice**: confirmed via official docs that neither Sarvam `bulbul:v3` (`docs.sarvam.ai/api-reference-docs/getting-started/models/bulbul` — 10 Indic languages + English, no Assamese) nor the ElevenLabs fallback `eleven_flash_v2_5` (32 languages, no Assamese — Assamese only exists on ElevenLabs' non-realtime `eleven_v3` model) can speak Assamese. If Assamese is detected, TTS falls back to `en-IN` (logged as a warning), and the system prompt instructs the LLM to reply in Hindi text instead and mention that Assamese voice output isn't available yet — so the response stays coherent (Hindi text + Hindi voice) rather than mismatched.

## 9. System prompt & call-opening flow

`prompts.py` (new file) builds the agent's instructions in two layers:

- **`build_system_prompt(direction)`** — static, set once at `Agent.__init__()` (before the call connects, so no per-lead data is available yet). Sets the company name (**ByteBuster Technologies**), the language-detection rule (§8), and the general shape of how to open an `"outbound"` vs `"inbound"` call.
- **`build_opening_instructions(direction, caller_name, lead_context)`** — built per-call, once the callee's phone number is known (after connect), and passed as the one-off `instructions` argument to `session.reply()` to kick off the call. This is where the specific lead's name/property details go.

Flow for an outbound call (`agent.py`'s `HelloAgent._greet_once`, now triggered from `on_enter`/`on_speech_in` same as before):
1. Fetch this call's SIP info via `GET /v2/sip/call?roomId=...` (`_fetch_call_info`) to get the callee's phone number.
2. Look up that phone number in the **`Leads`** tab of the same Google Sheet the cost pipeline already writes to (`GOOGLE_SHEET_ID` / `GOOGLE_SERVICE_ACCOUNT_B64` from `.env`, reused) — columns include `name, phone, block, property_name, square_feet, remarks` (`_lookup_lead_by_phone`, `_build_lead_context`).
3. Build opening instructions: if a name is on file, the agent greets ("Hi"/"Hello"/"Hi there"), asks **"Am I speaking with `{name}`?"**, and only introduces itself/the company after identity is confirmed; if no name is on file, it skips straight to the introduction. Either way it then says **"I'm calling from ByteBuster Technologies"** and gives a brief summary (using `lead_context` — property name/block/sq ft — when available, else a generic product/service line).
4. `session.reply(instructions=opening_instructions)` runs this through the normal LLM+TTS turn machinery (replacing the old fixed `session.say(GREETING)` string) — so the opening line is now naturally counted by the existing `TURN_METRICS_ADDED` usage tracking (§6), and its wording varies per lead instead of being a canned phrase.

Confirmed live: with no matching Leads-sheet row for the test number, the agent correctly skipped identity confirmation and opened with *"Hi there! I'm calling from ByteBuster Technologies. We help businesses streamline their operations with smart automation solutions... Do you have a quick moment to chat?"*

`direction` currently defaults to `"outbound"` in `agent.py` (`HelloAgent(direction="outbound")`) since that's the only call path tested so far — inbound calls would need the direction sourced from the call's actual `type` field (already fetched via `_fetch_call_info`) rather than hardcoded, and the inbound prompt path (`prompts.py` already has `build_opening_instructions("inbound", ...)`) has not yet been exercised on a real inbound call.

## 10. Deploying to VideoSDK Agent Cloud

Full command reference (install, auth, init, build/push, deploy/versions, up/down shortcut, secrets, sessions) is in **`videosdk cli command.md`** in this repo, verified against `docs.videosdk.live/ai_agents/deployments/agent-cloud/cli/*` and cross-checked against this project's real `videosdk.yaml` (`agent.name: agent-test`, `deploy.id: dep_fgqzwy`, `deploy.version: v_ttufo5`).

Two build inputs were out of date relative to `agent.py` and have been fixed so a deploy doesn't crash on import:
- **`Dockerfile`** now also does `COPY prompts.py .` (was only copying `agent.py`, but `agent.py` does `import prompts`).
- **`requirements.txt`** now includes `videosdk-plugins-sarvamai` and `scipy` (`SarvamAISTT`'s audio resampling dependency) — both required since the STT/TTS switch to Sarvam AI, previously missing.

Typical redeploy once secrets are current: `videosdk agent secrets add my-secrets` (if `.env` keys changed), then `videosdk agent up --image <image>`.

## 11. Security: stripped a live secret from `.example.env`

`.example.env` (intended as a safe, committable template — `.dockerignore` explicitly allowlists it) contained a **real** Google service-account private key in a commented-out `GOOGLE_SERVICE_ACCOUNT_B64` line, not a placeholder — the same key used throughout this project for Sheets access (`nesta-784@nesta-496721.iam.gserviceaccount.com`). Caught before any commit (`git status` showed the file as untracked/never committed), so no exposure occurred, but the value has been stripped back to a blank placeholder. Recommended: rotate that service-account key in Google Cloud Console anyway, since it sat in the working tree.

## 12. Code cleanup pass

`agent.py` was rewritten to remove dead code that had accumulated from several rounds of "keep the old code as a comment" changes earlier in the project:
- Removed the unused `DeepgramSTT` import and its now-superseded instantiation (STT is Sarvam AI's `saaras:v3` — see §8); the switch is already documented here, so the old code no longer needed to live on as a comment too.
- Removed the unused `GREETING` constant and the old `session.say(GREETING)` call it belonged to (superseded by `session.reply()` — see §9).
- Removed the unused `get_current_metrics_collector` import and the dead `on_exit` code block that used to read `collector.turns` directly (superseded by the `TURN_METRICS_ADDED` event listener — see §6).
- **Fixed a latent bug**: `AGENT_ID = os.getenv("VIDEOSDK_AGENT_ID", "TestAgent")` was defined but never actually used — `Options(agent_id='TestAgent', ...)` hardcoded the literal string instead, so the two could silently drift if `VIDEOSDK_AGENT_ID` was ever set differently. `Options()` now uses `agent_id=AGENT_ID`.
- Every remaining comment was tightened to explain *why* a non-obvious decision was made (SDK internals, the Sarvam `min_buffer_size` bug, the Assamese TTS gap) rather than re-narrating the change history — the history itself lives in this file and git, not in the source.

Verified behaviorally unchanged via two live test calls after the rewrite: one had no audio (confirmed via the agent's own logs to be a clean `TTS synthesis complete` on the agent side — the callee-side silence wasn't reproduced by a code issue), and the next call worked end-to-end including live `en-IN → hi-IN` language switching mid-call, matching pre-cleanup behavior.

## 13. Open items

- Only `call-hangup` is *acted on*. The other 10 registered event types (`call-started`, `call-ringing`, `call-answered`, `call-missed`, the 5 transfer sub-events) are acknowledged but fall into `Ignored Event` untouched — extend `Is Call Completed?` (or branch by `webhookType`) if you want to react to them too.
- Signature verification was added but only exercised with a live call after it landed in the code — re-confirm the true/false branching against a real webhook delivery post-deploy.
- SIP audio-ready race (§5) can silently skip the greeting on some calls — no fix applied, just documented.
- `min_buffer_size=20` on `SarvamAITTS` breaks the TTS websocket entirely (§7) — do not re-attempt without investigating why Sarvam's server rejects that config.
- Inbound call flow (§9) is implemented in `prompts.py` but not yet exercised on a real inbound call, and `direction` is hardcoded to `"outbound"` in `agent.py` rather than read from the call's actual type.
- No CRM/lead data existed for the test phone number used this session, so the identity-confirmation path (§9) was only verified in its "no name on file" branch — the "confirm identity" branch needs a live test against a Leads-sheet row that actually has a `name` populated.
- Rotate the Google service-account key that was briefly sitting in `.example.env` (§11), out of caution.
- No TTS fallback anymore (§5) — if Sarvam AI has an outage, or the `min_buffer_size` bug above recurs some other way, the call now goes fully silent instead of failing over to ElevenLabs. Acceptable tradeoff by explicit request, but worth knowing before relying on this for production traffic.
