"""Offline business snapshot contract. All input rows are synthetic."""
from datetime import date
import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from backend import business_data as business
from backend.control_store import ControlError
from scripts.bravo_revenue import export_dashboard as export, run
from scripts.bravo_revenue.model import CATEGORIES


@pytest.fixture
def inputs():
    matrix = {c: dict.fromkeys(("vp", "cl", "c5", "bt")) for c in CATEGORIES}
    matrix["002"]["bt"] = 100
    ref = {1: dict(sheet="T01.2026", net=100, vat=8, gross=108, throughput=12, handling=20,
                   items={k: 100 if k == "002" else 0 for k in CATEGORIES},
                   units=dict(vp=0, cl=0, c5=0, bt=100), matrix=matrix)}
    rows = [SimpleNamespace(doc="private-doc", line="private-line", copies=1,
                            invoice_number="private-invoice", booked=date(2026, 1, 2),
                            subtotal=90, vat=7, gross=97, invoice_status=2, account="51132",
                            category="002", service=None, commodity=None, uom="", qty=None,
                            amount=90, tax=7)]
    return rows, ref


@pytest.fixture
def report(inputs):
    rows, ref = inputs
    diagnostics = [dict(month=1, c5Gross=[], c5Sheet="C5.T1.2026", clTons=10, btTons=None,
                        reportCL=10, reportBT=2, teu=1, warnings=[],
                        cargo=[dict(flow="Xuất", name="Đá", cl=10, bt=2, total=12)])]
    result = run.report(rows, ref, diagnostics, 2026)
    run.reconcile(rows, [], result)
    result["asOf"] = "09:33 ngày 16/12/2026"
    return result


@pytest.fixture
def path(tmp_path, monkeypatch):
    p = tmp_path / "secret-folder" / "business.json"
    p.parent.mkdir()
    monkeypatch.setenv("DASHBOARD_BUSINESS_FILE", str(p))
    return p


def test_stable_identity_and_default_path(report, path, monkeypatch):
    export.save_report(path, report)
    current = business.load_report()
    digest = current.pop("report_id")
    assert current == report
    canonical = json.dumps({k: v for k, v in report.items() if k != "asOf"},
                           sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert digest == hashlib.sha256(canonical.encode()).hexdigest()
    monkeypatch.delenv("DASHBOARD_BUSINESS_FILE")
    monkeypatch.setattr(business, "DEFAULT_PATH", path)
    report["asOf"] = "10:34 ngày 17/12/2026"
    path.write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")
    assert business.load_report()["report_id"] == digest
    report["months"][0]["diag"]["teu"] = 2
    export.save_report(path, report)
    assert business.load_report()["report_id"] != digest


@pytest.mark.parametrize("payload", [
    None, b"{}", b"not json", b"\xff", b"[" * 2000, b"a" * 8193,
], ids=["missing", "empty", "invalid", "encoding", "deep", "size"])
def test_503_never_exposes_path(path, payload, monkeypatch):
    monkeypatch.setattr(business, "MAX_BYTES", 8192)
    if payload is not None:
        path.write_bytes(payload)
    with pytest.raises(ControlError) as err:
        business.load_report()
    assert err.value.status_code == 503
    assert err.value.code == ("BUSINESS_REPORT_MISSING" if payload is None else "BUSINESS_REPORT_INVALID")
    assert "secret-folder" not in str(err.value)


@pytest.mark.parametrize("key,value", [
    ("month", 2), ("month", True), ("diag.month", 2), ("diag.cargo.0.cl", float("inf")),
    ("diag.cargo.0.customer", "private"), ("posted.byCode.002.bt.1", 9),
    ("posted.audit.goods..net", 80), ("posted.audit.goods..lines", 1.0),
    ("posted.audit.invoice", "private"), ("ref.matrix.002.bt", 90), ("ref.gross", 110),
    ("ref.units.bt", 80), ("issued.net", 80), ("posted.vat", 2**53),
    ("ledger.issues", [["bt", "T01", 2, "warning", "private"]]),
])
def test_corrupt_export_rejected_without_overwriting_old_report(path, report, key, value):
    export.save_report(path, report)
    previous = path.read_bytes()
    node = report["months"][0]
    fields = key.split(".")
    for name in fields[:-1]:
        node = node[int(name)] if isinstance(node, list) else node[name]
    node[int(fields[-1]) if isinstance(node, list) else fields[-1]] = value
    with pytest.raises(ValueError):
        export.save_report(path, report)
    assert path.read_bytes() == previous
    path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ControlError) as err:
        business.load_report()
    assert err.value.status_code == 503 and "private" not in str(err.value)


def test_html_import_is_data_only_and_read_only(path, report, monkeypatch):
    html = path.with_suffix(".html")
    original = run.render(report) + "<script>throw new Error('never run')</script>"
    html.write_bytes(original.encode())
    monkeypatch.setattr(sys, "argv", ["export_dashboard", "--from-html", str(html), "--json-output", str(path)])
    export.main()
    assert json.loads(path.read_bytes()) == report
    assert html.read_bytes() == original.encode()
    assert "private-" not in path.read_text(encoding="utf-8")
    for invalid in (original + original, original.replace("application/json", "text/javascript"),
                    original.replace('id="data"', 'id="other"'),
                    original.replace('id="data"', 'id="data" src="external"'),
                    original.replace('"year":2026', '"year":2026,"year":2026')):
        html.write_bytes(invalid.encode())
        with pytest.raises(ValueError):
            export.main()
        assert json.loads(path.read_bytes()) == report


def test_cli_option_matches_html_without_diagnostics(path, inputs, monkeypatch):
    rows, ref = inputs
    folder = path.parent
    (folder / "2026 DOANH THU.xlsx").touch()
    monkeypatch.setattr(run, "load_reference", lambda *args: ref)
    monkeypatch.setattr(run, "read_sales", lambda *a, **kw: rows)
    monkeypatch.setattr(sys, "argv", ["run", "--folder", str(folder), "--output-dir", str(folder),
                                     "--skip-diagnostics", "--json-output", str(path)])
    run.main()
    assert json.loads(path.read_bytes()) == export.extract_report(folder / "Doanh-thu-Bravo-2026.html")
    assert "private-" not in path.read_text(encoding="utf-8")
