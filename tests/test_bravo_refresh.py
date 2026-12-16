"""Task Scheduler checks. No SQL connection or company files are used."""
from copy import deepcopy
from datetime import date
import hashlib
import json
from types import SimpleNamespace

import pytest

from backend.business_data import load_report
from scripts.bravo_revenue import bt_detail, cl_detail, diagnostics, refresh, run
from scripts.bravo_revenue.export_dashboard import save_report
from scripts.bravo_revenue.model import CATEGORIES


@pytest.fixture
def sales():
    return [SimpleNamespace(doc=i, copies=1, booked=date(2026, 1, 1), invoice_status=2,
                            gross=54, subtotal=50, vat=4, line=i, account="51132", category="002",
                            amount=50, tax=4, service=None, commodity=None, uom="", qty=None)
            for i in (1, 2)]


@pytest.fixture
def report(sales):
    matrix = {code: dict.fromkeys(("cl", "c5", "bt", "vp")) for code in CATEGORIES}
    matrix["002"]["bt"] = 100
    ref = {1: dict(sheet="T01.2026", gross=108, net=100, vat=8, throughput=10, handling=20,
                   units=dict(bt=100, cl=0, c5=0, vp=0), matrix=matrix,
                   items={c: 100 if c == "002" else 0 for c in CATEGORIES})}
    diag = [dict(month=1, c5Gross=[], c5Sheet="C5.T1", clTons=None, btTons=10, reportCL=0,
                 reportBT=10, teu=0, cargo=[], warnings=[])]
    result = run.report(sales, ref, diag, 2026)
    run.reconcile(sales, [], result)
    result["asOf"] = "08:00 ngày 15/12/2026"
    return result


@pytest.fixture
def output(tmp_path, monkeypatch):
    target = tmp_path / "outputs" / "bravo-revenue" / "business-review.json"
    monkeypatch.setenv("DASHBOARD_BUSINESS_FILE", str(target))
    monkeypatch.setattr(run, "ROOT", tmp_path)
    # No test should ever reach the real reader, even with a developer's env.
    monkeypatch.setattr(run, "read_sales", lambda *a, **kw: pytest.fail("unexpected SQL read"))
    return target


def test_refresh_repeat_and_archive(report, output, monkeypatch):
    def build(folder, year, *, unattended, trust_certificate):
        assert folder == output.parent and year == 2026
        assert unattended and not trust_certificate
        return report

    monkeypatch.setattr(run, "build_report", build)
    assert refresh.main(["--year", "2026", "--folder", str(output.parent)]) == 0
    original_id = load_report()["report_id"]
    report["asOf"] = "08:30 ngày 15/12/2026"
    assert refresh.refresh(output.parent, 2026, output) == (1, False)
    assert load_report()["asOf"] == report["asOf"]
    assert load_report()["report_id"] == original_id
    assert not output.with_suffix(".archive").exists()
    before = output.read_bytes()
    report["months"][0]["diag"]["teu"] = 3
    assert refresh.refresh(output.parent, 2026, output) == (1, True)
    assert load_report()["report_id"] != original_id
    archive = output.with_suffix(".archive") / (hashlib.sha256(before).hexdigest() + ".json")
    assert archive.read_bytes() == before
    monkeypatch.setattr(refresh, "save", lambda *a: pytest.fail("idempotent run rewrote a file"))
    assert refresh.refresh(output.parent, 2026, output) == (1, False)


@pytest.mark.parametrize("error", ["year", "period", "timestamp", "docs", "ledger", "diag", "net", "raw"])
def test_no_regression_or_malformed_report(report, output, monkeypatch, error):
    old = deepcopy(report)
    if error == "period":
        month2 = deepcopy(old["months"][0])
        month2["month"] = month2["diag"]["month"] = 2
        month2["ref"]["sheet"] = "T02.2026"
        old["months"].append(month2)
    save_report(output, old)
    before = output.read_bytes()
    month = report["months"][0]
    if error == "year":
        report["year"] = 2025
        month["ref"]["sheet"] = "T01.2025"
    elif error == "timestamp":
        report["asOf"] = "07:00 ngày 15/12/2026"
    elif error == "docs":
        month["posted"]["docs"] = month["issued"]["docs"] = 1
    elif error == "ledger":
        del month["ledger"]
    elif error == "diag":
        month["diag"] = {}
    elif error == "net":
        month["posted"]["net"] += 1
    elif error == "raw":
        month["invoice"] = "private"
    monkeypatch.setattr(run, "build_report", lambda *a, **kw: report)
    assert refresh.main(["--year", "2026"]) == 1
    assert output.read_bytes() == before
    assert not output.with_suffix(".archive").exists()


def test_lock_blocks_another_job_and_releases(report, output, monkeypatch):
    def build(*args, **kwargs):
        with pytest.raises(refresh.RefreshError, match="khóa"):
            refresh.refresh(output.parent, 2026, output)
        return report

    monkeypatch.setattr(run, "build_report", build)
    assert refresh.refresh(output.parent, 2026, output) == (1, True)
    assert refresh.refresh(output.parent, 2026, output) == (1, False)


def test_failed_reader_is_silent_and_leaves_old_report(report, output, monkeypatch, capsys):
    def fail(*args, **kwargs):
        print("secret")
        raise RuntimeError("secret")

    save_report(output, report)
    before = output.read_bytes()
    monkeypatch.setattr(run, "build_report", fail)
    assert refresh.main(["--year", "2026"]) == 1
    logs = capsys.readouterr()
    assert not logs.out and logs.err and "secret" not in logs.err
    assert output.read_bytes() == before


def test_handled_external_update_preserved(report, output, monkeypatch):
    save_report(output, report)
    external = dict(report, asOf="09:00 ngày 15/12/2026")

    def build(*a, **kw):
        save_report(output, external)
        return dict(report, asOf="08:30 ngày 15/12/2026")

    monkeypatch.setattr(run, "build_report", build)
    assert refresh.main(["--year", "2026"]) == 1
    assert json.loads(output.read_bytes()) == external


def test_excel_changed_during_read_keeps_old_report(report, sales, output, monkeypatch):
    save_report(output, report)
    for name in ("2026 DOANH THU.xlsx", "CUA LO 2026.xls", "BEN THUY 2026.xls"):
        (output.parent / name).touch()
    sheet = output.parent / "SẢN LƯỢNG 2026.xls"
    sheet.write_bytes(b"before")
    month = report["months"][0]
    monkeypatch.setattr(run, "load_reference", lambda *a: {1: month["ref"]})
    monkeypatch.setattr(cl_detail, "read_cl", lambda *a, **kw: [])
    monkeypatch.setattr(bt_detail, "read_bt", lambda *a, **kw: [])
    monkeypatch.setattr(diagnostics, "read_diagnostics", lambda *a, **kw: [month["diag"]])
    monkeypatch.setattr(run, "attach_evidence", lambda *a: None)

    def read_sales(year, last_month, *, trust_certificate, unattended):
        assert year == 2026 and last_month == 12 and unattended and not trust_certificate
        sheet.write_bytes(b"changed")
        return sales

    monkeypatch.setattr(run, "read_sales", read_sales)
    with pytest.raises(ValueError, match="Excel"):
        refresh.refresh(output.parent, 2026, output)
    assert json.loads(output.read_bytes()) == report


def test_bad_previous_and_conflicting_archive_are_preserved(report, output, monkeypatch):
    output.parent.mkdir(parents=True)
    output.write_bytes(b"invalid")
    monkeypatch.setattr(run, "build_report", lambda *a, **kw: pytest.fail("unneeded read"))
    assert refresh.main(["--year", "2026"]) == 1
    assert output.read_bytes() == b"invalid"
    save_report(output, report)
    assert refresh.main(["--year", "2027"]) == 1
    before = output.read_bytes()
    archive = output.with_suffix(".archive") / (hashlib.sha256(before).hexdigest() + ".json")
    archive.parent.mkdir()
    archive.write_bytes(b"unexpected")
    report["months"][0]["diag"]["teu"] = 5
    monkeypatch.setattr(run, "build_report", lambda *a, **kw: report)
    assert refresh.main(["--year", "2026"]) == 1
    assert output.read_bytes() == before
    assert archive.read_bytes() == b"unexpected"
