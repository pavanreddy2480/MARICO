import json
from datetime import datetime, timedelta, timezone

from marico.contracts import (CallClass, CallContext, CallResult, CallTask, Event, FollowUpKind,
                              Outcome, ProfileUpdate, Retailer, TaskType)
from marico.records import FileCallLog, JsonlEventSink, SqliteFollowUpStore, SqliteProfileStore

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 11, 20, 15, 0, tzinfo=IST)


def test_event_sink_partitions_and_strips_text(tmp_path):
    sink = JsonlEventSink(tmp_path)
    sink.emit(Event("e1", "turn.agent", T0, "RUN-1", {"turn_id": 1, "spoken_text": "namaste",
                                                      "nested": {"utterance": "x", "ok": 1}}))
    sink.emit(Event("e2", "call.started", T0, "RUN-2", {}))
    sink.close()
    f = tmp_path / "dt=2026-11-20" / "run_id=RUN-1" / "events.jsonl"
    rec = json.loads(f.read_text().strip())
    assert rec["payload"] == {"turn_id": 1, "nested": {"ok": 1}}
    assert "namaste" not in f.read_text()
    assert (tmp_path / "dt=2026-11-20" / "run_id=RUN-2" / "events.jsonl").exists()


def test_event_sink_flush_keeps_order(tmp_path):
    sink = JsonlEventSink(tmp_path)
    for i in range(50):
        sink.emit(Event(f"e{i}", "x", T0, "RUN-1", {"i": i}))
    sink.flush()
    lines = (tmp_path / "dt=2026-11-20" / "run_id=RUN-1" / "events.jsonl").read_text().splitlines()
    assert [json.loads(l)["payload"]["i"] for l in lines] == list(range(50))
    sink.close()


def test_call_log(tmp_path):
    log = FileCallLog(tmp_path)
    log.save_transcript("CALL-20261120-00012", [{"who": "agent", "text": "namaste"}])
    r = Retailer("R1", "A", "c", "s", "Hindi", "o", "g", "D1", "x", 1)
    task = CallTask("T1", "RUN-1", "R1", TaskType.SCHEDULED, CallClass.SERVICE, T0, 1, 1.0, "r")
    ctx = CallContext("CALL-20261120-00012", "RUN-1", task, r, "Hindi")
    log.save_call(CallResult("CALL-20261120-00012", Outcome.ORDER, has_order=True), ctx)
    d = tmp_path / "2026" / "11" / "20" / "CALL-20261120-00012"
    assert json.loads((d / "result.json").read_text())["outcome"] == "ORDER"
    assert json.loads((d / "transcript.json").read_text())[0]["text"] == "namaste"
    log.delete_call("CALL-20261120-00012")
    assert not d.exists()


def test_profile_store_rules():
    s = SqliteProfileStore(now=lambda: T0)
    assert not s.apply(ProfileUpdate("R1", "name", "x", 0.99))
    assert not s.apply(ProfileUpdate("R1", "notes", "likes tea", 0.5))
    assert s.apply(ProfileUpdate("R1", "notes", "likes tea", 0.9, "C1"))
    assert s.apply(ProfileUpdate("R1", "preferences.language", "English", 0.8))
    assert not s.apply(ProfileUpdate("R1", "preferences.", "x", 0.9))
    assert s.apply(ProfileUpdate("R1", "notes", "closed Sundays", 1.0, by="HUMAN"))
    assert not s.apply(ProfileUpdate("R1", "notes", "llm overwrite", 0.99))
    assert s.get("R1") == {"notes": "closed Sundays", "preferences.language": "English"}
    log = s.change_log("R1")
    assert [(e["old"], e["new"]) for e in log if e["field"] == "notes"] == [
        (None, "likes tea"), ("likes tea", "closed Sundays")]
    assert s.apply(ProfileUpdate("R1", "notes", "human again", 1.0, by="HUMAN"))


def test_followups():
    s = SqliteFollowUpStore(now=lambda: T0)
    a = s.create(FollowUpKind.CALLBACK, "R1", "C1", "after 5", T0 + timedelta(hours=2))
    s.create(FollowUpKind.COMPLAINT, "R1", "C1", "late delivery")
    s.create(FollowUpKind.INSIGHT, "R2", "C2", "other")
    items = s.open_items("R1")
    assert [i["kind"] for i in items] == ["CALLBACK", "COMPLAINT"]
    s.close(a)
    assert len(s.open_items("R1")) == 1
