from datetime import datetime, timedelta

from conftest import IST
from marico.contracts import CallClass, Checkpoint, Decision, ReasonCode, TaskType

S, P = CallClass.SERVICE, CallClass.PROMOTIONAL


def at(h: int, m: int = 0, day: int = 20) -> datetime:
    return datetime(2026, 11, day, h, m, tzinfo=IST)


def chk(gate, rid, cls=S, when=None, cp=Checkpoint.PRE_DIAL):
    return gate.check(rid, cls, TaskType.SCHEDULED, when or at(10), cp)


def test_dnc_retailers_blocked_at_every_checkpoint(gate):
    for rid in ("R001", "R025", "R082"):
        assert gate.is_suppressed(rid)
        for cp in Checkpoint:
            r = chk(gate, rid, cp=cp)
            assert (r.decision, r.reason) == (Decision.BLOCK, ReasonCode.DNC_RETAILER)
    assert chk(gate, "R002").decision is Decision.ALLOW


def test_suppress_is_immediate_and_audited(gate):
    gate.suppress("R002", "RETAILER_REQUEST", "CALL-1")
    gate.suppress("R002", "RETAILER_REQUEST", "CALL-1")  # idempotent
    assert chk(gate, "R002").reason is ReasonCode.DNC_RETAILER
    rows = gate.audit_rows("R002")
    assert rows and rows[-1]["decision"] == "BLOCK" and rows[-1]["reason_code"] == "DNC_RETAILER"


def test_erasure_reason(gate):
    gate.suppress("R003", "ERASURE")
    assert chk(gate, "R003").reason is ReasonCode.ERASED


def test_promotional_registry_rules(gate):
    assert chk(gate, "R100", P).reason is ReasonCode.DNC_REGISTRY          # DND, no consent
    assert chk(gate, "R100", S).decision is Decision.ALLOW                 # service is not scrubbed
    assert chk(gate, "R027", P).decision is Decision.ALLOW                 # DND + promo consent
    r = chk(gate, "R029", P)                                               # no registry record
    assert (r.decision, r.reason) == (Decision.DEFER, ReasonCode.REGISTRY_UNKNOWN)
    assert r.retry_at is not None
    assert chk(gate, "R002", P).reason is ReasonCode.NO_CONSENT            # not DND, no consent
    assert chk(gate, "R007", P).decision is Decision.ALLOW                 # promo consent


def test_stale_registry_defers(gate):
    r = gate.check("R100", P, TaskType.SCHEDULED, at(10, day=30), Checkpoint.SLOT)
    assert r.reason is ReasonCode.REGISTRY_UNKNOWN


def test_hours_defer_to_next_morning(gate):
    r = chk(gate, "R002", when=at(21, 0))
    assert (r.decision, r.reason) == (Decision.DEFER, ReasonCode.OUTSIDE_HOURS)
    assert r.retry_at == at(9, 0, day=21)
    assert chk(gate, "R002", when=at(8, 59)).retry_at == at(9, 0)
    assert chk(gate, "R002", when=at(20, 59)).decision is Decision.ALLOW


def test_plan_ignores_time_of_day(gate):
    assert chk(gate, "R002", when=at(23), cp=Checkpoint.PLAN).decision is Decision.ALLOW


def test_holiday(gate):
    r = gate.check("R002", S, TaskType.SCHEDULED, datetime(2026, 12, 25, 10, tzinfo=IST),
                   Checkpoint.SLOT)
    assert r.reason is ReasonCode.HOLIDAY
    assert r.retry_at == datetime(2026, 12, 26, 9, tzinfo=IST)


def test_daily_cap_and_min_gap(gate):
    gate.record_attempt("T1", "R002", at(9, 0))
    r = chk(gate, "R002", when=at(9, 30))
    assert (r.reason, r.retry_at) == (ReasonCode.MIN_GAP, at(10, 0))
    assert chk(gate, "R002", when=at(10, 0)).decision is Decision.ALLOW
    gate.record_attempt("T2", "R002", at(10, 0))
    gate.record_attempt("T3", "R002", at(11, 0))
    r = chk(gate, "R002", when=at(12, 0))
    assert (r.reason, r.retry_at) == (ReasonCode.DAILY_CAP, at(9, 0, day=21))


def test_weekly_cap(gate):
    for i, day in enumerate([14, 15, 16, 17, 18, 19]):
        gate.record_attempt(f"T{i}", "R002", at(10, day=day))
    r = chk(gate, "R002", when=at(10, day=20))
    assert r.reason is ReasonCode.WEEKLY_CAP
    assert r.retry_at == at(9, 0, day=21)  # the 14th ages out of the 7-day window on the 21st


def test_consent_withdrawn_without_flag(gate, db):
    db.execute("UPDATE contact_consent SET status='WITHDRAWN' WHERE retailer_id='R003'")
    assert chk(gate, "R003").reason is ReasonCode.NO_CONSENT


def test_open_escalation_defers(gate):
    gate.set_open_escalation("R004", True)
    assert chk(gate, "R004").reason is ReasonCode.OPEN_ESCALATION
    gate.set_open_escalation("R004", False)
    assert chk(gate, "R004").decision is Decision.ALLOW


def test_every_block_and_defer_audited(gate):
    chk(gate, "R001")
    chk(gate, "R002", when=at(22))
    rows = gate.audit_rows()
    assert [r["reason_code"] for r in rows] == ["DNC_RETAILER", "OUTSIDE_HOURS"]
    assert all(r["checkpoint"] == "PRE_DIAL" for r in rows)
