# Latency Budget and Decisions

A phone conversation feels natural when the agent starts replying about **one second** after the retailer stops talking. Past about 1.5 seconds the retailer starts to repeat themselves or talk over the agent. This doc sets a budget for each step of a turn, names the slowest steps, and lists the design decisions that follow. The numbers are typical ranges, not measurements of our system. **We must measure each step in the prototype and replace them.**

---

## 1. Where the time goes in one turn

```
retailer stops talking
  -> [A] end-of-speech detection         (wait to be sure they have finished)
  -> [B] speech-to-text final result
  -> [C] LLM: first token                (+ tool calls, each adds another LLM round trip)
  -> [D] our own code: gate, DB, order engine (usually tiny)
  -> [E] text-to-speech: first audio chunk
  -> [F] network and telephony           (both directions)
agent starts talking
```

| Step | Typical range | Target in our design | Comment |
|---|---|---|---|
| A. End-of-speech detection | 300 to 700 ms | 300 to 400 ms | Waiting too little cuts the retailer off. Waiting too long adds dead air. |
| B. STT final result | 100 to 300 ms after end of speech (streaming) | about 150 ms | Must be a streaming STT. Batch STT adds a second or more. |
| C. LLM time to first token | 300 to 800 ms for a fast model, 1 to 3 s for a large one | **under 500 ms** | **The slowest and most variable step.** |
| C2. Each extra tool-call round trip | adds one more LLM call (300 to 800 ms) | 0 or 1 per turn | **A turn with two tool calls can cost over 1.5 s on its own.** |
| D. Our code (gate, SQLite, order engine) | 1 to 20 ms in process | under 20 ms | Not a problem if it stays in process and in memory. |
| E. TTS first audio | 150 to 400 ms | about 200 ms | Needs a streaming TTS. |
| F. Network and telephony | 100 to 300 ms round trip | about 150 ms | Place the servers close to the telephony provider and in India. |
| **Total** | | **about 1.0 to 1.4 s** | |

**The step with the highest latency is the LLM turn (C, plus C2 when tools are called).** It is the largest single item and the one that grows. The second is the end-of-speech wait (A), which is a deliberate pause. STT and TTS are each small if they stream.

---

## 2. Decisions

**Make the LLM turn short and rare**
1. **A fast model for live turns.** Use a small, low-latency model for the conversation, with a fixed system prompt first so the provider can cache it. Use a larger model only off the call: summaries, profile updates, test evaluation. **Decided: pick the model by measurement (see the campaign doc, section 6).**
2. **Small opening context.** About 3 to 5 suggested SKUs with quantities, language, open items. A short prompt means a faster first token (already decided in the data-layer doc).
3. **Prefetch instead of calling tools.** Before the call, prepare the stock for the suggested SKUs in memory, and add it to the prompt once identity is confirmed (see the two-phase context in doc 01). The agent already knows what is available for those SKUs, with no tool call. Tools are used only for SKUs it didn't expect.
4. **At most one tool call per turn, and in parallel when possible.** If a turn needs several lookups (stock for two SKUs), issue them in one step.
   - **Turns with a write action** (`set_quantity`, `confirm_order`) need two passes through the model: one to emit the tool call and one to speak after the result. To keep the delay down, the model starts its reply with a short spoken acknowledgement (for example "Ji, 15 piece") **in the same pass as the tool call**. The acknowledgement streams to text-to-speech while the tool runs (a few milliseconds), so the first audio is not delayed by the second pass. The budget in section 1 applies to the first audio.
5. **Do the deterministic work in code, outside the LLM.** Quantity parsing, SKU matching against the small catalogue, stock checks, price math and the read-back text are code. The LLM only decides what to say and which action to take.
6. **Stream everything.** Stream STT, LLM tokens and TTS together. The TTS starts on the first sentence while the LLM is still writing the rest.

**Time:** the current time is put in each turn's prompt after the cached part, and `get_current_time()` exists only as a fallback, so reading the clock never costs an LLM round trip.

**Read-only pre-lookup and async rules:** see [07-recommendation-api-and-async.md](07-recommendation-api-and-async.md). After each retailer utterance, code resolves products and checks stock and puts the results in the LLM prompt, which saves a tool round trip on most turns. Speculative tool calls are limited to read-only lookups. Nothing that writes (cart, confirm, reserve) is ever speculative.

**Hide the unavoidable wait**
7. **Short lead-in phrases.** If a turn needs a slower step (a stock lookup that misses the prefetch, a human handover), the agent says "Ji, ek second dekhta hoon" immediately, in the retailer's language. Use them rarely so they do not sound robotic.
8. **Pre-generated audio for fixed lines.** The greeting, AI and recording notice, goodbye and callback confirmations are rendered ahead and cached per language, so they play with no TTS delay.
9. **Short replies.** One or two sentences per turn. Long replies take longer to speak, and the read-back is the only long one.

**Keep our own code and data off the critical path**
10. **Hot data in memory.** The retailer's context, catalogue, stock for the suggested SKUs and the suppression set are loaded into memory before the call. No disk or network reads during a turn.
11. **Compliance gate before dialing, not during the call.** The `PRE_DIAL` check runs a few seconds before the call starts. A "don't call again" mid-call writes to memory first and to the database afterwards.
12. **Write asynchronously.** Events, logs, transcripts, profile updates and analytics writes go to a queue and are flushed in the background. The only synchronous write during a call is the order confirmation, and that is a single quick insert plus the stock reservation, done right after the retailer says yes.
13. **Do heavy work after the call.** Summary, profile updates and quality checks run after hang-up.

**Handle interruptions and slowness**
14. **Barge-in.** If the retailer talks while the agent is speaking, stop speaking right away and listen.
15. **Timeouts and fallbacks.** If the LLM has not replied within about 2.5 s, play a lead-in phrase. If it exceeds about 6 s, say sorry, ask the retailer to repeat, and flag the call. A failed tool call falls back to a safe line ("let me have a colleague call you"), never to a guess.
16. **Telephony.** Pick a provider with servers in India and connect over WebSocket streaming, not by polling.

**Where latency does NOT matter**
- The planner, the scheduler, the DND scrub, the analytics pipeline and the post-call jobs run outside the call and can take seconds or minutes.

---

## 3. Measuring it

Log these per turn (as `turn.*` and `tool.called` events from the analytics doc): end-of-speech wait, STT time, LLM time to first token, number of tool calls and their time, TTS time to first audio, total time from end of speech to first agent audio.

- **Targets:** median under 1.2 s, 95th percentile under 2.0 s.
- **Alert** when the 95th percentile goes above the target, and chart it by language, model and prompt version.
- **Test:** the scenario harness (CS01 to CS19) runs in voice mode with a latency report, not only a pass or fail.

---

## 4. Order of work

1. Build the text-mode agent and log the LLM time to first token and tool-call counts per turn.
2. Choose the live model from measured numbers, not from reputation.
3. Add streaming STT and TTS and measure the full turn.
4. Add prefetch, lead-in phrases and cached audio, then measure again.
5. Tune the end-of-speech wait per language.

## 5. Decisions

1. **Decided:** build our own pipeline (Pipecat, with Sarvam speech), not a managed voice platform.
2. **Open until measured:** the live model, the STT and TTS vendors and the exact timeout values. Chosen on measured latency and Indian language quality.
