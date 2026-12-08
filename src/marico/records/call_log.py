"""Call folders: <root>/YYYY/MM/DD/<call_id>/{transcript.json,result.json}."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from marico.contracts import CallContext, CallId, CallResult


class FileCallLog:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def folder(self, call_id: CallId) -> Path:
        parts = call_id.split("-")
        if len(parts) >= 2 and len(parts[1]) == 8 and parts[1].isdigit():
            d = parts[1]
            return self.root / d[:4] / d[4:6] / d[6:] / call_id
        return self.root / "undated" / call_id

    def _dump(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8")

    def save_call(self, result: CallResult, ctx: CallContext) -> None:
        data = asdict(result)
        data["outcome"] = result.outcome.value
        data.update(run_id=ctx.run_id, task_id=ctx.task.task_id,
                    retailer_id=ctx.retailer.retailer_id, language=ctx.language,
                    scheduled_at=ctx.task.scheduled_at.isoformat(), call_class=ctx.task.call_class.value,
                    task_type=ctx.task.task_type.value)
        self._dump(self.folder(result.call_id) / "result.json", data)

    def save_transcript(self, call_id: CallId, turns: Sequence[Mapping[str, Any]]) -> None:
        self._dump(self.folder(call_id) / "transcript.json", list(turns))

    def delete_call(self, call_id: CallId) -> None:
        """Erasure: remove the whole folder."""
        import shutil
        shutil.rmtree(self.folder(call_id), ignore_errors=True)
