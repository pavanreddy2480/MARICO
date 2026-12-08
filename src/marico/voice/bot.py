"""Browser voice bot: Pipecat WebRTC + Sarvam STT/TTS + the real agent from app.build_app.

Run:   SARVAM_API_KEY=... python -m marico.voice.bot      (Pipecat runner; open the printed URL)
Env:   MARICO_RETAILER (default R043), MARICO_LLM_MODEL (default sarvam-105b), MARICO_OUT (default out/live)

UNTESTED against live Sarvam and a real browser: no key in the build sandbox. Verified offline:
the bridge, barge-in, language-switch frames and pipeline construction (tests/test_bot.py).
"""
from __future__ import annotations

import os
from typing import Any

from pipecat.frames.frames import Frame, TTSUpdateSettingsFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transcriptions.language import Language

from marico.app import App, build_app
from marico.contracts import CallContext
from marico.voice.agent_processor import AgentBridge
from marico.voice.languages import code_for, tts_language
from marico.voice.sarvam_chat import SarvamChatClient


def tts_language_frame(language: str) -> Frame:
    """Frame that points the Sarvam voice at `language` (Hindi if it has no voice)."""
    code = code_for(tts_language(language))
    return TTSUpdateSettingsFrame(delta=SarvamTTSService.Settings(language=Language(code)))


def build_voice_pipeline(app: App, ctx: CallContext, key: str, transport_in: Any, transport_out: Any
                         ) -> tuple[Pipeline, AgentBridge]:
    stt = SarvamRealtimeSTTService(api_key=key)
    tts = SarvamTTSService(api_key=key)
    bridge = AgentBridge(app.agent, ctx, language_frame=tts_language_frame)
    return Pipeline([transport_in, stt, bridge, tts, transport_out]), bridge


async def bot(runner_args: Any) -> None:
    """Pipecat runner entry point: one browser connection = one call."""
    from pipecat.runner.utils import create_transport
    from pipecat.transports.base_transport import TransportParams

    key = os.environ["SARVAM_API_KEY"]
    transport = await create_transport(runner_args, {
        "webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)})
    llm = SarvamChatClient(key, os.getenv("MARICO_LLM_MODEL", "sarvam-105b"))
    app = build_app(llm, out_dir=os.getenv("MARICO_OUT", "out/live"))
    ctx = app.start_call(os.getenv("MARICO_RETAILER", "R043"))
    pipeline, _ = build_voice_pipeline(app, ctx, key, transport.input(), transport.output())
    task = PipelineTask(pipeline, params=PipelineParams(allow_interruptions=True))

    @transport.event_handler("on_client_disconnected")  # type: ignore[untyped-decorator]
    async def _gone(_t: Any, _c: Any) -> None:
        await task.cancel()

    try:
        await PipelineRunner(handle_sigint=False).run(task)
    finally:
        app.finish_call(ctx, "browser_closed")
        app.close()
        await llm.aclose()


if __name__ == "__main__":
    from pipecat.runner.run import main
    main()
