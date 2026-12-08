"""Non-blocking JSONL event sink: data/raw/events/dt=DATE/run_id=RUN/events.jsonl."""
from __future__ import annotations

import json
import queue
import threading
from dataclasses import asdict
from datetime import timezone
from pathlib import Path
from typing import Any, Optional

from marico.contracts import Event

# Payload keys that would carry spoken words; never written to the event log.
FORBIDDEN_KEYS = frozenset({"spoken_text", "utterance", "transcript", "retailer_text",
                            "agent_text", "said", "turn_text"})


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in FORBIDDEN_KEYS}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def event_to_dict(event: Event) -> dict[str, Any]:
    d = asdict(event)
    d["occurred_at_utc"] = event.occurred_at.astimezone(timezone.utc).isoformat()
    d["occurred_at"] = event.occurred_at.isoformat()
    d["payload"] = _clean(dict(event.payload))
    return d


class JsonlEventSink:
    def __init__(self, root: Path | str, flush_interval: float = 0.2) -> None:
        self.root = Path(root)
        self._q: queue.Queue[Optional[Event]] = queue.Queue()
        self._interval = flush_interval
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def emit(self, event: Event) -> None:
        self._q.put(event)

    def path_for(self, event: Event) -> Path:
        day = event.occurred_at.date().isoformat()
        return self.root / f"dt={day}" / f"run_id={event.run_id}" / "events.jsonl"

    def _write(self, batch: list[Event]) -> None:
        by_file: dict[Path, list[str]] = {}
        for e in batch:
            line = json.dumps(event_to_dict(e), default=str, ensure_ascii=False)
            by_file.setdefault(self.path_for(e), []).append(line)
        for path, lines in by_file.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")

    def _run(self) -> None:
        while True:
            batch: list[Event] = []
            try:
                item = self._q.get(timeout=self._interval)
            except queue.Empty:
                continue
            stop = item is None
            if item is not None:
                batch.append(item)
            while True:
                try:
                    nxt = self._q.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    stop = True
                else:
                    batch.append(nxt)
            try:
                if batch:
                    self._write(batch)
            finally:
                for _ in range(len(batch) + (1 if stop else 0)):
                    self._q.task_done()
            if stop:
                return

    def flush(self) -> None:
        self._q.join()

    def close(self) -> None:
        self._q.put(None)
        self._thread.join(timeout=5)
