"""Exercise the read-through refresh without a network or project database."""
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from backend import business_refresh as live
from backend.business_data import load_report, parse_report
from backend.business_files import report_lock
from scripts.bravo_revenue.export_dashboard import save_report
from scripts.bravo_revenue.run import reconcile, report


def line(i, **extra):
    fields = dict(doc=1, copies=1, booked=date(2026, 2, 2), invoice_status=1,
                  gross=108, subtotal=100, vat=8, line=i, account="51131", category="002",
                  amount=100, tax=8, service=900, service_name="Bốc xếp xe - tàu",
                  commodity=34, cargo_name="Đá", uom="Tấn", qty=Decimal("1.25"))
    return SimpleNamespace(**{**fields, **extra})


@pytest.fixture
def source(tmp_path, monkeypatch):
    file = tmp_path / "report.json"
    monkeypatch.setenv("DASHBOARD_BUSINESS_FILE", str(file))
    monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "30")
    monkeypatch.delenv("BRAVO_TRUST_CERTIFICATE", raising=False)
    monkeypatch.setattr(live, "_retry_after", {})
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls(2026, 3, 1, 7, 30, tzinfo=tz)
    monkeypatch.setattr(live, "datetime", Clock)
    matrix = {code: dict.fromkeys(("cl", "c5", "bt", "vp")) for code in live.CATEGORIES}
    matrix["002"]["cl"] = 100
    ref = {1: dict(sheet="T01.2026", gross=108, net=100, vat=8, throughput=10, handling=20,
                   units=dict(bt=0, cl=100, c5=0, vp=0), matrix=matrix,
                   items={c: 100 if c == "002" else 0 for c in live.CATEGORIES})}
    rows = [line(1, booked=date(2026, 1, 1))]
    data = report(rows, ref, [], 2026)
    reconcile(rows, None, data)
    save_report(file, dict(data, asOf="07:00 ngày 01/03/2026"))
    queries = []

    def fetch(*a, **kw):
        queries.append((a, kw))
        return [line(10), line(11, doc=2, booked=date(2026, 3, 1), invoice_status=0)]
    monkeypatch.setattr(live, "read_sales", fetch)
    return file, queries


def test_read_pending_once_without_changing_approved_basis(source):
    file, queries = source
    before = load_report()
    data, status = live.refresh_if_due(before)
    assert status == "updated"
    assert queries == [((2026, 3), dict(first_month=2, trust_certificate=False,
                                        unattended=True, timeout_seconds=18))]
    assert data["report_id"] == before["report_id"] and data["months"] == before["months"]
    assert data["asOf"] == before["asOf"]
    assert data["provisionalAsOf"] == "07:30 ngày 01/03/2026"
    assert [m["month"] for m in data["provisional"]] == [2, 3]
    assert [m["issued"]["docs"] for m in data["provisional"]] == [1, 0]
    assert not any("ref" in m or "ledger" in m for m in data["provisional"])
    assert live.refresh_if_due(load_report()) == (data, "current")
    assert len(queries) == 1
    payload = json.loads(file.read_bytes())
    for k, value in (("month", 1), ("ref", before["months"][0]["ref"]), ("ledger", {})):
        bad = deepcopy(payload)
        bad["provisional"][0][k] = value
        with pytest.raises(ValueError):
            parse_report(json.dumps(bad).encode())


def test_busy_disabled_and_scoped_period_skip_queries(source, monkeypatch):
    file, queries = source
    data = load_report()
    with report_lock(file):
        assert live.refresh_if_due(data) == (data, "busy")
    assert live.refresh_if_due(dict(data, year=2025))[1] == "year"
    assert live.refresh_if_due(dict(data, months=data["months"] * 3))[1] == "closed"
    monkeypatch.delenv("DASHBOARD_BRAVO_REFRESH_MINUTES")
    assert live.refresh_if_due(data) == (data, None)
    assert not queries


@pytest.mark.parametrize("reason", ["timeout", "truncated", "gap", "out_of_scope", "bad_totals", "write"])
def test_failure_does_not_rewrite_or_retry_immediately(source, monkeypatch, caplog, reason):
    file, queries = source
    assert live.refresh_if_due(load_report())[1] == "updated"
    data = json.loads(file.read_bytes())
    data.pop("provisionalAsOf")
    save_report(file, data)
    before = file.read_bytes()
    current = load_report()

    def fail(*a, **kw):
        raise RuntimeError("fake-private-error")

    def read(*a, **kw):
        queries.append(True)
        if reason == "timeout":
            fail()
        return {"truncated": [], "gap": [line(1, booked=date(2026, 3, 1))],
                "out_of_scope": [line(1, booked=date(2026, 1, 1))],
                "bad_totals": [line(1, amount=22)],
                "write": [line(1), line(2, doc=2, booked=date(2026, 3, 1))]}[reason]

    monkeypatch.setattr(live, "read_sales", read)
    if reason == "write":
        monkeypatch.setattr(live, "save", fail)
    for _ in range(2):
        assert live.refresh_if_due(current) == (current, "failed")
    assert len(queries) == 2
    assert before == file.read_bytes() and "fake-private-error" not in caplog.text


@pytest.mark.parametrize("changes,bucket", [
    ({}, "quay"), ({"service": 1059, "service_name": "Bốc xếp xe - kho"}, "other"),
    ({"service_name": "Phí cân hàng"}, "other"), ({"category": "009"}, "other"),
    ({"commodity": None}, "missing"), ({"invoice_status": 6}, "adjustment"),
    ({"qty": Decimal("-1.3")}, "adjustment"), ({"account": "7111"}, "ambiguous"),
])
def test_breakdown_follows_document_service_and_unit(source, changes, bucket):
    rows = [line(1, **changes)]
    data = json.loads(source[0].read_bytes())
    data["provisional"] = live.pending_months(rows, 2026, 2, 2)
    reconcile(rows, None, {"months": [], "provisional": data["provisional"]})
    parse_report(json.dumps(data).encode())
    item, = data["provisional"][0]["posted"]["audit"]["goods"].values()
    assert item["tonBreakdown"][bucket] == float(rows[0].qty)
    item["tonBreakdown"]["quay"] += 1
    with pytest.raises(ValueError):
        parse_report(json.dumps(data).encode())


def test_repeated_weight_services_and_missing_tons_do_not_create_throughput():
    rows = [line(1), line(2), line(3, qty=None), line(4, uom="Cont"),
            line(5, category="004", service=885, service_name="Phí cân hàng")]
    for r in rows:
        r.gross, r.subtotal, r.vat = 540, 500, 40
    data = {"months": [], "provisional": live.pending_months(rows, 2026, 2, 2)}
    reconcile(rows, None, data)
    goods = data["provisional"][0]["posted"]["audit"]["goods"]["Đá"]
    assert goods["tonQty"] == 3.75
    assert goods["tonBreakdown"] == dict(quay=0, ambiguous=2.5, missing=0,
                                         other=1.25, adjustment=0, unknownQty=1)
