import pytest
from pipecat.frames.frames import TranscriptionFrame, TTSSpeakFrame
from pipecat.tests.utils import run_test
from marico.contracts import AgentChunk
from marico.voice.agent_processor import AgentBridge


class FakeAgent:
    async def _s(self, t):
        yield AgentChunk(t, "Hindi"); yield AgentChunk("", "Hindi", final=True)
    def opening(self, ctx): return self._s("Namaste")
    def handle_utterance(self, ctx, text, c=1.0): return self._s("Suna: " + text)


@pytest.mark.asyncio
async def test_bridge_opens_and_replies():
    b = AgentBridge(FakeAgent(), ctx=None)  # type: ignore[arg-type]
    down, _ = await run_test(b, frames_to_send=[TranscriptionFrame("order", "u", "t")],
                             expected_down_frames=None)
    texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert texts[0] == "Namaste" and "Suna: order" in texts
