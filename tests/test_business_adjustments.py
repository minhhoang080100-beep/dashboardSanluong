"""Business-review tests use an isolated control database and synthetic users."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import sqlite3
from threading import Barrier

import pytest

from backend.business_adjustments import (
    approved_amounts, create_adjustment, decide_adjustment, list_adjustments,
)
from backend.control_store import ControlError, ControlStore


REPORT = "audit-a"
OTHER = "audit-b"
PROPOSAL = dict(month=2, category="003", net=-500, vat=40, reason="Mẫu", reference="PX-1")


@pytest.fixture
def state(tmp_path):
    store = ControlStore(tmp_path / "control.sqlite3", plan_approval_policy="allow_self")
    with store._db(write=True) as db:
        people = [store._insert_user(db, name, name.title(), "admin", ["cua_lo", "ben_thuy"],
                                     "synthetic-account", permissions=[])
                  for name in ("creator", "reviewer", "third")]
        db.execute("UPDATE users SET must_change_password=0")
    return store, *people


def submit(store, user, report_id=REPORT, **updates):
    return create_adjustment(store, user, report_id, **{**PROPOSAL, **updates})


def decide(store, actor, item, decision="approved", note="", report_id=REPORT):
    return decide_adjustment(store, actor, report_id, item["id"], decision=decision, note=note)


def test_persisted_review_is_scoped_preserves_original_names_and_signed_amounts(state):
    store, creator, reviewer, _ = state
    item = submit(store, {**creator, "display_name": "Forged"}, reason="  Mẫu  ", reference=" PX-1 ")
    assert item == {
        **PROPOSAL, "id": item["id"], "report_id": REPORT, "status": "pending",
        "created_by": creator["id"], "created_by_name": "Creator", "created_at": item["created_at"],
        "reviewed_by": None, "reviewed_by_name": None, "reviewed_at": None, "note": "",
    }
    assert datetime.fromisoformat(item["created_at"]).tzinfo
    assert approved_amounts(store, REPORT) == [] and list_adjustments(store, creator, OTHER) == []
    with pytest.raises(ControlError) as absent:
        decide(store, reviewer, item, report_id=OTHER)
    assert absent.value.status_code == 404
    approved = decide(store, reviewer, item, note="  Chấp thuận  ")
    assert approved == {**item, "status": "approved", "reviewed_by": reviewer["id"],
                        "reviewed_by_name": "Reviewer", "reviewed_at": approved["reviewed_at"],
                        "note": "Chấp thuận"}
    assert datetime.fromisoformat(approved["reviewed_at"]).tzinfo
    with store._db(write=True) as db:
        db.execute("UPDATE users SET display_name='Changed'")
    reopened = ControlStore(store.path)
    assert list_adjustments(reopened, reviewer, REPORT) == [approved]


def test_projection_only_has_the_four_public_fields_of_approved_rows_in_requested_report(state):
    store, creator, reviewer, _ = state
    submit(store, creator)
    decide(store, reviewer, submit(store, creator), "rejected", "Lập trùng")
    decide(store, creator, submit(store, creator), "cancelled")
    decide(store, reviewer, submit(store, creator, OTHER), report_id=OTHER)
    decide(store, reviewer, submit(store, creator, vat=-(10**12), net=0))
    decide(store, reviewer, submit(store, creator, vat=0, net=10**12))
    assert approved_amounts(store, REPORT) == [
        {"month": 2, "category": "003", "net": 0, "vat": -(10**12)},
        {"month": 2, "category": "003", "net": 10**12, "vat": 0},
    ]


@pytest.mark.parametrize("decision", ["approved", "rejected", "cancelled"])
def test_separation_of_duties_is_independent_of_plan_policy_and_decisions_are_final(state, decision):
    store, creator, reviewer, _ = state
    item = submit(store, creator)
    actor, forbidden = (creator, reviewer) if decision == "cancelled" else (reviewer, creator)
    with pytest.raises(ControlError) as denied:
        decide(store, forbidden, item, decision, "Ghi chú")
    assert denied.value.status_code == 403
    assert list_adjustments(store, creator, REPORT) == [item]
    saved = decide(store, actor, item, decision, "Ghi chú")
    assert saved["status"] == decision and saved["reviewed_by"] == actor["id"]
    with pytest.raises(ControlError) as closed:
        decide(store, reviewer, item)
    assert closed.value.status_code == 409
    assert list_adjustments(store, creator, REPORT) == [saved]


@pytest.mark.parametrize("change, expected", [
    ("role='manager'", 403), ("role='viewer'", 403),
    ("""terminals='["cua_lo"]'""", 403), ("""terminals='["ben_thuy"]'""", 403),
    ("is_active=0", 401), ("must_change_password=1", 403),
])
def test_every_user_action_rechecks_current_permissions_and_status(state, change, expected):
    store, creator, reviewer, _ = state
    item = submit(store, creator)
    with store._db(write=True) as db:
        db.execute(f"UPDATE users SET {change} WHERE id=?", (reviewer["id"],))
    for action in (lambda: list_adjustments(store, reviewer, REPORT),
                   lambda: submit(store, reviewer), lambda: decide(store, reviewer, item)):
        with pytest.raises(ControlError) as denied:
            action()
        assert denied.value.status_code == expected
    assert list_adjustments(store, creator, REPORT) == [item]


@pytest.mark.parametrize("changes", [
    {"month": 0}, {"month": 13}, {"month": True}, {"month": "2"},
    {"category": "006"}, {"category": 3}, {"category": None}, {"category": "?"},
    {"net": 0, "vat": 0}, {"net": 1.2}, {"net": True}, {"vat": False}, {"vat": "12"},
    {"net": 10**12 + 1}, {"vat": -(10**12) - 1}, {"net": None},
    {"reason": " "}, {"reason": None}, {"reason": "a" * 1001},
    {"reference": "\n"}, {"reference": "a" * 256}, {"reference": "a\0b"},
    {"report_id": " "}, {"report_id": None}, {"report_id": "a" * 129},
])
def test_invalid_proposal_writes_nothing(state, changes):
    store, creator, *_ = state
    with pytest.raises(ControlError) as invalid:
        submit(store, creator, **changes)
    assert invalid.value.status_code == 422
    assert list_adjustments(store, creator, REPORT) == []


@pytest.mark.parametrize("decision,note", [
    ("pending", ""), ("approve", ""), ("rejected", " "), ("approved", "a" * 1001), ("rejected", None),
])
def test_invalid_decision_keeps_the_proposal_pending(state, decision, note):
    store, creator, reviewer, _ = state
    item = submit(store, creator)
    with pytest.raises(ControlError) as invalid:
        decide(store, reviewer, item, decision, note)
    assert invalid.value.status_code == 422
    assert list_adjustments(store, creator, REPORT) == [item]


def test_concurrent_reviews_have_a_single_winner(state):
    store, creator, reviewer, third = state
    item = submit(store, creator)
    gate = Barrier(2)

    def review(user, decision):
        gate.wait(timeout=5)
        try:
            return decide(store, user, item, decision, "Ghi chú")["status"]
        except ControlError as conflict:
            return conflict.status_code

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(review, reviewer, "approved"), pool.submit(review, third, "rejected")]
        outcomes = [f.result(timeout=15) for f in futures]
    final, = list_adjustments(store, creator, REPORT)
    assert final["status"] in {"approved", "rejected"}
    assert set(outcomes) == {409, final["status"]}
    assert len(approved_amounts(store, REPORT)) == int(final["status"] == "approved")


def test_database_prevents_rewriting_history_even_by_replace(state):
    store, creator, reviewer, _ = state
    item = submit(store, creator)
    saved = decide(store, reviewer, item)
    with sqlite3.connect(store.path) as db:
        for sql in ("UPDATE business_adjustments SET net=2", "DELETE FROM business_adjustments",
                    "UPDATE business_decisions SET status='rejected'", "DELETE FROM business_decisions",
                    "INSERT OR REPLACE INTO business_adjustments SELECT * FROM business_adjustments",
                    "INSERT OR REPLACE INTO business_decisions SELECT * FROM business_decisions"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)
    assert list_adjustments(store, creator, REPORT) == [saved]
