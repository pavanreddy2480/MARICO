"""Pipecat bridge: final transcript in -> ConversationAgent -> spoken chunks out.

Sits between the STT and TTS services. A new final transcript while the agent is still
speaking/thinking cancels the previous turn (barge-in is handled by Pipecat's
InterruptionFrame, which also cancels the running turn here).
"""
from __future__ import annotations

import asyncio
from typing import Optional

from typing import Callable

from pipecat.frames.frames import (EndTaskFrame, Frame, InterruptionFrame, StartFrame,
                                   TranscriptionFrame, TTSSpeakFrame, VADUserStartedSpeakingFrame)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from marico.contracts import CallContext, ConversationAgent


class AgentBridge(FrameProcessor):
    def __init__(self, agent: ConversationAgent, ctx: CallContext,
                 language_frame: Optional[Callable[[str], Frame]] = None, barge_in: bool = True,
                 **kw: object) -> None:
        """language_frame(language) builds the frame that sets the TTS voice language; it is pushed
        at the start of the call and whenever ctx.language changes. barge_in: when the STT service
        reports the caller started speaking, cancel the running turn and interrupt the speech."""
        super().__init__(**kw)  # type: ignore[arg-type]
        self._agent, self._ctx = agent, ctx
        self._lang_frame, self._barge_in = language_frame, barge_in
        self._lang = ""
        self._task: Optional[asyncio.Task[None]] = None
        self._opened = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame):
            await self.push_frame(frame, direction)
            if not self._opened:
                self._opened = True
                await self._sync_language()
                self._start(self._agent.opening(self._ctx))
        elif isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM:
            self._cancel()
            self._start(self._agent.handle_utterance(self._ctx, frame.text))
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            await self.push_frame(frame, direction)
            if self._barge_in and self._task and not self._task.done():
                self._cancel()
                await self.push_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
        elif isinstance(frame, InterruptionFrame):
            self._cancel()
            await self.push_frame(frame, direction)
        else:
            await self.push_frame(frame, direction)

    def _start(self, stream: object) -> None:
        self._task = asyncio.create_task(self._run(stream))  # type: ignore[arg-type]

    def _cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

    async def _run(self, stream) -> None:  # type: ignore[no-untyped-def]
        try:
            async for ch in stream:
                await self._sync_language()
                if ch.text:
                    await self.push_frame(TTSSpeakFrame(ch.text))
                if ch.end_call:
                    await self.push_frame(EndTaskFrame(), FrameDirection.UPSTREAM)
        except asyncio.CancelledError:
            pass

    async def _sync_language(self) -> None:
        if self._lang_frame and self._ctx.language != self._lang:
            self._lang = self._ctx.language
            await self.push_frame(self._lang_frame(self._lang))

    async def wait_idle(self) -> None:
        if self._task:
            await asyncio.gather(self._task, return_exceptions=True)
