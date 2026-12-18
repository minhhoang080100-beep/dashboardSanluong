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
        return [line(9, doc=3, booked=date(2026, 1, 1)), line(10), line(11, doc=2, booked=date(2026, 3, 1), invoice_status=0)]
    monkeypatch.setattr(live, "read_sales", fetch)
    return file, queries


def test_full_year_ignores_excel_and_reloads_all_months(source):
    file, queries = source
    before = load_report()
    data, status = live.refresh_if_due(before)
    assert status == "updated"
    assert queries == [((2026, 3), dict(first_month=1, trust_certificate=False,
                                        unattended=True, timeout_seconds=18))]
    assert data["source"] == "bravo" and data["asOf"] == "07:30 ngày 01/03/2026"
    assert set(data) == {"year", "asOf", "labels", "months", "source", "report_id", "spec_index"}
    assert data["spec_index"]["1"]["Đá"]["tons"] == [1, 1]
    assert [m["month"] for m in data["months"]] == [1, 2, 3]
    assert [m["issued"]["docs"] for m in data["months"]] == [1, 1, 0]
    for month in data["months"]:
        assert set(month) == {"month", "posted", "issued"}
        assert set(month["posted"]["audit"]) == {"goods"}
        assert month["posted"]["audit"]["goods"]["Đá"]["tonByUnit"] == {"cl": 1.25}
    assert live.refresh_if_due(load_report()) == (data, "current")
    assert len(queries) == 1
    assert len(list(file.parent.glob("report.2026.*.json"))) == 1
    payload = json.loads(file.read_bytes())
    for k, value in (("month", 2), ("ref", before["months"][0]["ref"]), ("ledger", {})):
        bad = deepcopy(payload)
        bad["months"][0][k] = value
        with pytest.raises(ValueError):
            parse_report(json.dumps(bad).encode())
    payload["months"][0]["posted"]["audit"]["goods"]["Đá"]["tonByUnit"]["bt"] = 0.1
    with pytest.raises(ValueError):
        parse_report(json.dumps(payload).encode())


def test_spec_index_bootstraps_once_and_rejects_raw_identifiers(source):
    file, queries = source
    data, _ = live.refresh_if_due(load_report())
    original = json.loads(file.read_bytes())
    old = dict(original)
    old.pop("spec_index")
    file.write_text(json.dumps(old), encoding="utf8")
    assert live.refresh_if_due(load_report()) == (data, "updated")
    assert live.refresh_if_due(load_report()) == (data, "current")
    assert len(queries) == 2
    for changes in ({"keys": ["private-document"]}, {"tons": [1, 2]}, {"number": "5"}):
        bad = deepcopy(original)
        bad["spec_index"]["1"]["Đá"].update(changes)
        with pytest.raises(ValueError):
            parse_report(json.dumps(bad).encode())


def test_signed_tax_and_invoice_statuses_survive_native_projection(source, monkeypatch):
    rows = [line(1, booked=date(2026, 1, 2), uom=" TẤN ", invoice_number="private-id", vat=7, gross=107),
            line(2, doc=2, invoice_status=0, amount=0, subtotal=0, tax=-4, vat=-4, gross=-4, qty=None),
            line(3, doc=3, invoice_status=12)]
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: rows)
    data, status = live.refresh_if_due(load_report())
    assert status == "updated" and b"private-id" not in source[0].read_bytes()
    jan, feb = data["months"]
    assert jan["issued"]["vatDelta"] == 1 and jan["issued"]["taxMismatch"] == 1
    goods = jan["posted"]["audit"]["goods"]["Đá"]
    # A VAT mismatch leaves the invoice total unreconciled, so no quay allocation.
    assert goods["tonBreakdown"]["ambiguous"] == goods["tonQty"] == jan["posted"]["tonQty"] == 1.25
    assert goods["tonBreakdown"]["quay"] == 0
    assert (feb["posted"]["vatOnlyCount"], feb["posted"]["vatOnly"]) == (1, -4)
    assert set(feb["posted"]["invoiceStatuses"]) == {"0", "12"}
    assert feb["issued"]["invoiceStatuses"] == {} and feb["issued"]["vatOnlyCount"] == 0


def test_reject_partial_inconsistent_or_identifying_status_data(source):
    live.refresh_if_due(load_report())
    payload = json.loads(source[0].read_bytes())
    for case in ("missing", "key", "balance", "subset", "count", "references", "detail", "zero", "delta"):
        bad = deepcopy(payload)
        jan = bad["months"][0]
        s = jan["posted"]
        group = s["invoiceStatuses"]["1"]
        if case == "missing":
            del s["vatOnly"]
        elif case == "key":
            s["invoiceStatuses"]["01"] = s["invoiceStatuses"].pop("1")
        elif case == "balance":
            group["net"] += 1
        elif case == "subset":
            jan["issued"]["invoiceStatuses"]["1"]["missingNumbers"] = 0
        elif case == "count":
            group["missingNumbers"] = 2
        elif case == "references":
            group["matchingReferences"] = 2
        elif case == "detail":
            group["invoice_number"] = "private"
        elif case == "zero":
            s["vatOnly"] = 1
        elif case == "delta":
            s["vatDelta"] = 1
        if case != "subset":
            jan["issued"] = deepcopy(s)
        with pytest.raises(ValueError):
            parse_report(json.dumps(bad).encode())


@pytest.mark.parametrize("outage", [True, False])
@pytest.mark.parametrize("has_statuses", [True, False])
def test_migrate_recent_bravo_snapshot_once_or_keep_it_on_error(source, monkeypatch, outage, has_statuses):
    file, queries = source
    live.refresh_if_due(load_report())
    old = json.loads(file.read_bytes())
    for month in old["months"]:
        for mode in ("posted", "issued"):
            month[mode].pop("cargoReview")
            if not has_statuses:
                for key in ("invoiceStatuses", "vatDelta", "vatOnlyCount", "vatOnly"):
                    month[mode].pop(key)
    save_report(file, old)
    original = file.read_bytes()
    before = load_report()
    archive = file.with_name(f"report.2026.{before['report_id']}.json")
    if outage:
        monkeypatch.setattr(live, "read_sales", lambda *a, **kw: [])
        assert live.refresh_if_due(before) == (before, "failed")
        assert original == file.read_bytes() and not archive.exists()
    else:
        data, status = live.refresh_if_due(before)
        assert status == "updated" and archive.read_bytes() == original
        assert data["months"][0]["posted"]["invoiceStatuses"]["1"]["docs"] == 1
        assert "cargoReview" in data["months"][0]["posted"]
        assert live.refresh_if_due(data) == (data, "current") and len(queries) == 2


def test_cargo_details_must_be_safe_consistent_subsets_of_the_goods(source):
    live.refresh_if_due(load_report())
    original = json.loads(source[0].read_bytes())
    for change in ("raw", "partial", "unknown", "empty", "services", "quantity", "count", "modes"):
        data = deepcopy(original)
        month = data["months"][0]
        review = month["posted"]["cargoReview"]
        if change == "raw":
            review["inferred"]["description"] = "Private text"
        elif change == "partial":
            del month["issued"]["cargoReview"]
        elif change == "unknown":
            review["invalid"] = {}
        elif change == "empty":
            review["alias"]["vat"] = 3
        elif change == "services":
            review["service"]["lines"] = 1
        elif change == "quantity":
            review["inferred"].update(lines=1, net=100, tonQty=-1)
        elif change == "count":
            review["inferred"].update(lines=2, net=100)
        elif change == "modes":
            month["issued"]["cargoReview"]["alias"]["lines"] = 1
        with pytest.raises(ValueError):
            parse_report(json.dumps(data).encode())


def test_no_seed_and_busy_or_disabled_reader(source, monkeypatch):
    file, queries = source
    data = load_report()
    with report_lock(file):
        assert live.refresh_if_due(data) == (data, "busy")
    file.unlink()
    data, status = live.refresh_if_due(None)
    assert status == "updated" and load_report() == data
    monkeypatch.delenv("DASHBOARD_BRAVO_REFRESH_MINUTES")
    assert live.refresh_if_due(data) == (data, None)
    assert len(queries) == 1


def test_old_snapshot_never_serves_excel_even_on_failure(source, monkeypatch):
    before = load_report()
    january = before["months"][0]
    january["ref"]["net"] = 999999
    january["posted"]["byCode"]["002"] = {"cl": [75, 6], "c5": [25, 2]}
    january["posted"]["audit"]["evidence"] = [{"label": "private"}]
    before["provisional"] = [dict(january, month=2)]
    before["provisionalAsOf"] = "07:10 ngày 01/03/2026"
    result = live.dashboard_report(before)
    assert result["asOf"] == before["provisionalAsOf"]
    assert [m["month"] for m in result["months"]] == [1, 2]
    posted = result["months"][0]["posted"]
    assert posted["net"] == 100 and posted["byCode"] == {"002": {"cl": [100, 8]}}
    assert set(posted["audit"]) == {"goods"}
    assert set(result["months"][0]) == {"month", "posted", "issued"}
    assert "private" not in json.dumps(result)
    assert "c5" in january["posted"]["byCode"]["002"]


def test_complete_year_is_reread_even_when_every_month_has_a_baseline(source, monkeypatch):
    previous, status = live.refresh_if_due(load_report())
    assert status == "updated"
    data = json.loads(source[0].read_bytes())
    data["asOf"] = "06:30 ngày 01/03/2026"
    save_report(source[0], data)
    rows = [line(1, booked=date(2026, 1, 1), subtotal=90, amount=90, gross=98),
            line(2, doc=2), line(3, doc=3, booked=date(2026, 3, 1))]
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: rows)
    data, status = live.refresh_if_due(load_report())
    assert status == "updated"
    assert previous["report_id"] != data["report_id"]
    assert data["months"][0]["posted"]["net"] == 90


def test_year_transition_without_excel(source, monkeypatch):
    previous = load_report()
    class NewYear(datetime):
        @classmethod
        def now(cls, tz):
            return cls(2027, 1, 3, 14, 0, tzinfo=tz)
    monkeypatch.setattr(live, "datetime", NewYear)
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: [])
    assert live.refresh_if_due(previous) == (previous, "year")
    assert previous == load_report()
    live._retry_after.clear()
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: [line(1, booked=date(2027, 1, 3))])
    result, status = live.refresh_if_due(previous)
    assert status == "updated" and result["year"] == 2027 and len(result["months"]) == 1


def test_cancelled_document_requires_two_consistent_reads(source, monkeypatch):
    first = [line(1, booked=date(2026, 1, 1)), line(2, doc=2, booked=date(2026, 1, 1))]
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: first)
    data, status = live.refresh_if_due(load_report())
    assert status == "updated" and data["months"][0]["posted"]["docs"] == 2
    data.pop("report_id")
    data["asOf"] = "06:30 ngày 01/03/2026"
    save_report(source[0], data)
    current = load_report()
    attempts = iter([first[:1], first, first[:1], first[:1]])
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: next(attempts))
    assert live.refresh_if_due(current) == (current, "failed")
    assert load_report() == current
    live._retry_after.clear()
    result, status = live.refresh_if_due(current)
    assert status == "updated" and result["months"][0]["posted"]["docs"] == 1


@pytest.mark.parametrize("reason", ["timeout", "truncated", "gap", "out_of_scope", "bad_totals", "write"])
def test_failure_does_not_rewrite_or_retry_immediately(source, monkeypatch, caplog, reason):
    file, queries = source
    assert live.refresh_if_due(load_report())[1] == "updated"
    data = json.loads(file.read_bytes())
    data["asOf"] = "06:30 ngày 01/03/2026"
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
                "out_of_scope": [line(1, booked=date(2026, 4, 1))],
                "bad_totals": [line(1, amount=22, booked=date(2026, 1, 1))],
                "write": [line(3, doc=3, booked=date(2026, 1, 1)), line(1), line(2, doc=2, booked=date(2026, 3, 1))]}[reason]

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
