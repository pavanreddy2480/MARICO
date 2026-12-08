import asyncio, json, httpx, pytest
from marico.contracts import AgentChunk, LLMEvent, LLMMessage, ToolCall
from marico.voice.agent_loop import AgentLoop, split_sentences
from marico.voice.languages import code_for, language_for, tts_language
from marico.voice.sarvam_chat import SarvamChatClient
from marico.voice.stub_agent import DEMO_RETAILER, EndCall, demo_task


def sse(*chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return body.encode()


def test_sentences():
    assert split_sentences("Namaste ji. Kaise ho? Main") == (["Namaste ji.", "Kaise ho?"], "Main")


def test_languages():
    assert code_for("Tamil") == "ta-IN" and language_for("hi-IN") == "Hindi"
    assert tts_language("Assamese") == "Hindi"


@pytest.mark.asyncio
async def test_sarvam_chat_stream_text_and_tool():
    seen = {}
    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content); seen["h"] = req.headers
        return httpx.Response(200, content=sse(
            {"choices": [{"delta": {"content": "Namaste. "}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "end_", "arguments": "{\"a\""}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "call", "arguments": ": 1}"}}]}}]}))
    c = SarvamChatClient("k", transport=httpx.MockTransport(handler))
    evs = [e async for e in c.stream([LLMMessage("user", "hi")], [EndCall()])]
    assert [e.kind for e in evs] == ["text_delta", "tool_call", "done"]
    assert evs[1].tool_call == ToolCall("c1", "end_call", {"a": 1})
    assert seen["h"]["api-subscription-key"] == "k" and seen["body"]["tools"][0]["function"]["name"] == "end_call"


class FakeLLM:
    model_id = "fake"
    def __init__(self): self.n = 0
    async def stream(self, messages, tools, max_tokens=300, temperature=0.3):
        self.n += 1
        if self.n == 1:
            yield LLMEvent("text_delta", text="Ek second. Dekh raha hoon")
            yield LLMEvent("tool_call", tool_call=ToolCall("c1", "end_call", {}))
        else:
            assert messages[-1].role == "tool"
            yield LLMEvent("text_delta", text="Dhanyavaad.")
        yield LLMEvent("done")


@pytest.mark.asyncio
async def test_agent_loop_streams_ack_before_tool_and_ends():
    a = AgentLoop(FakeLLM(), [EndCall()], lambda c: "sys", lambda t: DEMO_RETAILER)
    ctx = a.start_call(demo_task())
    chunks = [c async for c in a.handle_utterance(ctx, "bye")]
    texts = [c.text for c in chunks if c.text]
    assert texts == ["Ek second.", "Dekh raha hoon", "Dhanyavaad."]
    assert chunks[-1].final and chunks[-1].end_call and ctx.end_requested
