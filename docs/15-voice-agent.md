# 15. Voice agent

The voice agent is the main thing we build. This doc says how a spoken call works, what is built and tested, and what is not yet tested.

## 1. Stack (decided)

| Part | Choice | Behind which contract |
|---|---|---|
| Pipeline and transport | Pipecat 1.18, browser WebRTC with Pipecat's prebuilt UI | `Channel` |
| Speech to text | Sarvam realtime STT (`saaras`, language auto-detect), Pipecat `SarvamRealtimeSTTService` | `SpeechToText` |
| Text to speech | Sarvam `bulbul:v3` (or `v4-flash` if faster), Pipecat `SarvamTTSService` | `TextToSpeech` |
| Chat model | Sarvam `sarvam-105b` first, through `SarvamChatClient` (OpenAI-compatible `/v2`, streaming and tools) | `LLMClient` |
| Other options | Any OpenAI-compatible model by changing `base_url` and `model_id`; or the Claude API with a small adapter | `LLMClient` |
| Fallback | Browser speech recognition and synthesis (Hindi, English only) | same contracts |

The chat model is chosen by measuring: first-token time, tool-call reliability in Hindi, and cost. Sarvam is the default because it is built for Indian languages; the swap is one constructor argument.

## 2. How one turn flows

```
mic -> Sarvam STT (final transcript) -> AgentBridge -> AgentLoop -> LLMClient (streams)
        ^                                                   | sentences
        |                                                   v
   barge-in: InterruptionFrame cancels the turn <-  TTSSpeakFrame -> Sarvam TTS -> speaker
```

- `AgentBridge` (Pipecat frame processor) turns each final transcript into `handle_utterance` and each `AgentChunk` into a `TTSSpeakFrame`. It speaks the opening when the call starts. An interruption or a new transcript cancels the running turn.
- `AgentLoop` streams the model output, cuts it into sentences, and yields each sentence at once so the voice starts on the first sentence. If the model calls a tool, the text before the call is spoken first (this is the write-turn acknowledgement from doc 06), then the tool runs, then the model continues. Up to 4 tool rounds per turn.
- Tool errors come back to the model as short safe messages (`UNKNOWN_TOOL`, `IdentityNotVerified`, ...), never as stack traces.
- `end_call` sets `ctx.end_requested`; the last chunk carries `end_call=True` and the bridge ends the pipeline after the speech.
- The current time is put in front of each user turn by the `now_text` hook, in addition to the `get_current_time` tool.

## 3. Languages

`voice/languages.py` maps the workbook's language names to codes (`Hindi` to `hi-IN`). Sarvam's pages disagree about text-to-speech for Malayalam and Odia; Assamese has no voice. Rule: speak the retailer's language if it has a voice, otherwise Hindi (`tts_language`). Switching language mid-call updates `ctx.language` and the TTS language setting. **To verify with a key:** a probe of each of the 10 languages.

## 4. What is built and tested (offline)

Code is in `src/marico/voice/`; tests in `tests/` (run `pytest`; the whole suite has 123 tests).

- `sarvam_chat.py`: streaming and tool-call parsing, tested against a fake HTTP transport.
- `agent_loop.py`: sentence streaming, acknowledgement before a tool, tool rounds, hang-up, tool log, low-confidence marker.
- `agent_processor.py` (`AgentBridge`): final transcript in, spoken chunks out; **barge-in** (when the STT reports the caller started speaking, the running turn is cancelled and an `InterruptionFrame` stops the speech); **language frames** (the TTS voice follows `ctx.language`, Hindi for Assamese).
- `bot.py`: the Pipecat runner entry point `bot(runner_args)`. It builds the **real agent** from `app.build_app` (all modules), a WebRTC transport, Sarvam STT and TTS, and finishes the call (call record, events) when the browser disconnects. `tests/test_bot.py` checks that the pipeline builds with the real agent, and that the real agent speaks its opening and a reply through the bridge.
- `languages.py`, `stub_agent.py` (kept for a voice-only smoke test).

## 5. What is not tested

- Anything against the live Sarvam services: needs `SARVAM_API_KEY` (not available when this was built). Auth headers were taken from Pipecat's own Sarvam client.
- The browser: microphone, speaker, the WebRTC page, and `create_transport` in a real runner.
- Barge-in in practice: it relies on Sarvam's VAD events reaching the bridge; if interruptions do not work, check that `vad_signals` is enabled in the STT settings.
- Real latency numbers and voice quality.

## 6. First run (checklist for you)

1. `python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`, copy `.env.example` to `.env`, set `SARVAM_API_KEY`.
2. `python -m pytest` (offline tests, no key needed).
3. `SARVAM_API_KEY=... python -m marico.voice.bot`, open the URL it prints, allow the microphone, and speak Hindi. Optional: `MARICO_RETAILER=R062` to pick another retailer (never R001, R025, R082: do-not-call).
4. Note the first-audio time per turn; if the Sarvam model's tool calls are unreliable, change `MARICO_LLM_MODEL` or the client (section 1).
5. Afterwards: `python -m marico.dashboard out/live` to see the call, order and compliance records.

## 7. Next build steps

Run CS01-CS19 with the live model (fixtures already exist), tune the prompt, measure latency, then page buttons for the dashboard controls.
