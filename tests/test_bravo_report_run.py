"""Offline boundary tests for generating the internal business report."""
import json
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from scripts.bravo_revenue import run


def test_embedded_payload_is_data_and_cannot_close_script():
    unsafe = {"name": "</script><div>not a tag & more</div>"}
    html = run.render(unsafe)
    data = html.split('id="data">', 1)[1].split('</script>', 1)[0]
    assert '<' not in data
    assert json.loads(data) == unsafe
    assert 'src="http' not in html


def test_missing_or_ambiguous_input_stops_before_sql(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run", "--folder", str(tmp_path)])
    monkeypatch.setattr(run, "read_sales", lambda *a, **kw: pytest.fail("SQL should not be called"))
    for name in ("~$2026 DOANH THU.xlsx", "2026 DOANH THU A.xlsx", "2026 DOANH THU B.xlsx"):
        (tmp_path / name).touch()
    with pytest.raises(ValueError, match="đúng một"):
        run.main()
    (tmp_path / "2026 DOANH THU A.xlsx").unlink()
    monkeypatch.setattr(run, "load_reference", lambda *args: {1: {}})
    with pytest.raises(ValueError, match="CUA LO"):
        run.main()


def test_cli_without_diagnostics_writes_only_aggregates(tmp_path, monkeypatch):
    book = tmp_path / "2026 DOANH THU.xlsx"
    book.write_bytes(b"original")
    target = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["run", "--folder", str(tmp_path),
                                     "--output-dir", str(target), "--skip-diagnostics"])
    monkeypatch.setattr(run, "load_reference", lambda *args: {1: {"net": 9}})
    row = SimpleNamespace(
        doc="private-document", line="private-line", copies=1, booked=date(2026, 1, 5),
        subtotal=10, vat=1, gross=11, invoice_status=2, account="51132", category="002",
        service=None, commodity=None, uom="", qty=None, amount=10, tax=1,
    )
    monkeypatch.setattr(run, "read_sales", lambda *args, **kwargs: [row])
    run.main()
    html = (target / "Doanh-thu-Bravo-2026.html").read_text(encoding="utf-8")
    month = json.loads(html.split('id="data">')[1].split('</script>')[0])["months"][0]
    assert month["posted"]["net"] == 10 and month["ref"]["net"] == 9
    assert month["diag"] == {}
    assert "private-document" not in html and "private-line" not in html
    assert book.read_bytes() == b"original"
    assert len(list(target.iterdir())) == 1
