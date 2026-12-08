import pytest
from pipecat.frames.frames import (InterruptionFrame, TTSSpeakFrame, TTSUpdateSettingsFrame,
                                   VADUserStartedSpeakingFrame, TranscriptionFrame)
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.tests.utils import run_test
from marico.app import build_app
from marico.contracts import AgentChunk
from marico.sim.day import PolicyLLM
from marico.voice.agent_processor import AgentBridge
from marico.voice.bot import build_voice_pipeline, tts_language_frame


class SlowAgent:
    """Speaks one sentence, then waits (so a barge-in can cancel it)."""
    async def _s(self, t):
        import asyncio
        yield AgentChunk(t, "Hindi")
        await asyncio.sleep(5)
        yield AgentChunk("never spoken", "Hindi")
    def opening(self, ctx): return self._s("Namaste")
    def handle_utterance(self, ctx, text, c=1.0): return self._s("Suna")


class Ctx:
    language = "Hindi"


@pytest.mark.asyncio
async def test_barge_in_cancels_turn_and_interrupts():
    b = AgentBridge(SlowAgent(), Ctx())  # type: ignore[arg-type]
    down, _ = await run_test(b, frames_to_send=[VADUserStartedSpeakingFrame()], expected_down_frames=None)
    kinds = [type(f).__name__ for f in down]
    assert "InterruptionFrame" in kinds and "never spoken" not in [getattr(f, "text", "") for f in down]


@pytest.mark.asyncio
async def test_language_frame_pushed_at_start():
    class A(SlowAgent):
        async def _s(self, t):
            yield AgentChunk(t, "Hindi")
    ctx = Ctx()
    b = AgentBridge(A(), ctx, language_frame=tts_language_frame)  # type: ignore[arg-type]
    down, _ = await run_test(b, frames_to_send=[], expected_down_frames=None)
    assert any(isinstance(f, TTSUpdateSettingsFrame) for f in down)


def test_assamese_speaks_hindi_voice():
    f = tts_language_frame("Assamese")
    assert str(f.delta.language) == "hi-IN" or getattr(f.delta.language, "value", "") == "hi-IN"


def test_real_pipeline_builds_with_real_agent(tmp_path):
    app = build_app(PolicyLLM(), out_dir=tmp_path)
    ctx = app.start_call("R043")
    pipeline, bridge = build_voice_pipeline(app, ctx, "test-key", FrameProcessor(), FrameProcessor())
    assert bridge is not None and pipeline is not None
    app.close()


def test_bot_entry_point_exists():
    import marico.voice.bot as b
    assert callable(b.bot)


@pytest.mark.asyncio
async def test_real_agent_through_bridge_speaks_opening_and_reply(tmp_path):
    app = build_app(PolicyLLM(), out_dir=tmp_path)
    ctx = app.start_call("R043")
    b = AgentBridge(app.agent, ctx, language_frame=tts_language_frame)
    down, _ = await run_test(b, frames_to_send=[TranscriptionFrame("haan main hi hoon", "u", "t")],
                             expected_down_frames=None)
    texts = [f.text for f in down if isinstance(f, TTSSpeakFrame)]
    assert any("Marico ka AI assistant" in t for t in texts)      # opening with AI disclosure
    assert any("Ek second" in t for t in texts)                    # reply before the identity tool
    app.close()
