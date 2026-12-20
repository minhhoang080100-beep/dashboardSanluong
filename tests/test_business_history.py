"""Archive and quarter regression tests using isolated stores and generated Bravo rows."""
from datetime import date
from io import BytesIO
import json

from openpyxl import load_workbook
import pytest

from backend import business_refresh as live
from backend.business_data import load_report, report_path
from backend.business_files import report_lock
from test_business_api import api, REPORT, PROPOSALS, PROPOSAL
from test_business_refresh import line


def year_rows(year, months):
    return [line(i, doc=i, booked=date(year, i, 1), amount=i*100, subtotal=i*100, gross=i*108, tax=i*8, vat=i*8)
            for i in months]


@pytest.fixture
def bravo(api, monkeypatch):
    year = live.datetime.now(live.VIETNAM).year
    monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "30")
    for key in ("USER", "PASSWORD", "SERVER"):
        monkeypatch.setenv("BRAVO_" + key, "synthetic")
    calls = []

    def fetch(requested, last, **kw):
        calls.append((requested, last, kw["first_month"]))
        return year_rows(requested, range(1, last+1))

    monkeypatch.setattr(live, "read_sales", fetch)
    monkeypatch.setattr(live, "_retry_after", {})
    data, status = live.refresh_if_due(None)
    assert status == "updated" and data["year"] == year
    calls.clear()
    return year - 1, calls, api.headers["admin"]


def test_prior_year_read_only_access_and_pinned_quarter_export(api, bravo):
    prior, calls, admin = bravo
    before = report_path().read_bytes()
    url = f"{REPORT}?year={prior}"
    for name in ("viewer", "manager", "local", "scoped"):
        assert api.client.get(url, headers=api.headers[name]).status_code == 403
    assert not calls
    result = api.client.get(url, headers=admin)
    assert result.status_code == 200, result.text[:120]
    data = result.json()
    assert data["historical"] and data["report"]["year"] == prior
    assert "spec_index" not in data["report"]
    assert not any(data[k] for k in ("can_edit_specs", "can_manage", "can_lookup_invoices", "spec_ready"))
    assert data["available_years"] == [prior+1, prior]
    key = data["report"]["report_id"]
    assert api.client.get(url, headers=admin).json() == data
    assert api.client.post(PROPOSALS, headers=admin, json=dict(PROPOSAL, report_id=key)).status_code == 409
    export = f"/api/business/export?year={prior}&quarter=2&report_id={key}"
    response = api.client.get(export, headers=admin)
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    assert len(book.sheetnames) == 7 and f"Bravo-{prior}-Q2" in response.headers["Content-Disposition"]
    assert "QUÝ 2" in book["DT mặt hàng"]["C2"].value
    assert book["DT mặt hàng"]["E6"].value == 1500
    assert api.client.get(export+"&month=1", headers=admin).status_code == 422
    assert api.client.get(export+"&spec_revision="+"f"*64, headers=admin).status_code == 409
    assert api.client.get(export.replace(key, load_report()["report_id"]), headers=admin).status_code == 409
    assert api.client.get(export.replace(str(prior), str(prior-1), 1), headers=admin).status_code == 404
    assert calls == [(prior, 12, 1)] and report_path().read_bytes() == before


def test_corrupt_or_mislabelled_archives_never_replace_active_report(api, bravo):
    prior, calls, admin = bravo
    file = report_path()
    path = file.with_name(f"{file.stem}.{prior}." + "a"*64 + ".json")
    path.write_bytes(file.read_bytes())
    url = f"{REPORT}?year={prior}"
    assert api.client.get(url, headers=admin).status_code == 503
    path.write_text("broken")
    assert api.client.get(url, headers=admin).status_code == 503
    assert api.client.get(REPORT, headers=admin).json()["report"]["year"] == prior+1
    assert not calls


def test_no_wrong_year_no_incomplete_archive_and_no_unconfigured_sql(api, bravo, monkeypatch):
    prior, calls, admin = bravo
    file = report_path()
    before = file.read_bytes()
    url = f"{REPORT}?year={prior}"
    with report_lock(file):
        assert api.client.get(url, headers=admin).status_code == 409
    assert not calls
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: year_rows(prior, [1,2]))
    assert api.client.get(url, headers=admin).status_code == 409
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: year_rows(prior, [1,3]))
    assert api.client.get(url, headers=admin).status_code == 503
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: [])
    assert api.client.get(url, headers=admin).status_code == 404
    monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "0")
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: pytest.fail("unexpected SQL read"))
    assert api.client.get(url, headers=admin).status_code == 404
    assert api.client.get(REPORT+f"?year={prior+2}", headers=admin).status_code == 404
    assert file.read_bytes() == before and list(file.parent.glob("*.json")) == [file]


def test_latest_usable_archive_is_chosen_by_timestamp_not_filename(api, bravo, monkeypatch):
    prior, calls, admin = bravo
    file = report_path()
    monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "0")
    for months, hour in [(3, "08"), (2, "06")]:
        rows = year_rows(prior, range(1, months+1))
        data = live._aggregate_sales(rows, prior, 1, months, f"{hour}:00 ngày 30/03/{prior}")
        key = live.report_digest({k: data[k] for k in ("year","labels","months")})
        file.with_name(f"{file.stem}.{prior}.{key}.json").write_text(json.dumps(data), encoding="utf8")
    report = api.client.get(f"{REPORT}?year={prior}", headers=admin).json()["report"]
    assert len(report["months"]) == 3
    assert api.client.get(f"/api/business/export?quarter=2&year={prior}&report_id="+report["report_id"],
                          headers=admin).status_code == 422
    assert not calls


def test_first_request_after_rollover_keeps_earlier_version_and_confirms_full_year(api, bravo):
    prior, calls, admin = bravo
    rows = year_rows(prior, range(1, 13))
    december = live._aggregate_sales(rows, prior, 1, 12, f"08:00 ngày 15/12/{prior}")
    december["spec_index"] = live.build_index(rows)
    original = json.dumps(december)
    file = report_path()
    file.write_text(original, encoding="utf8")
    url = f"{REPORT}?year={prior}"
    response = api.client.get(url, headers=admin)
    assert response.status_code == 200
    value = response.json()
    assert value["historical"] and not value["archive_incomplete"]
    assert value["report"]["year"] == prior and value["active_year"] == prior+1
    assert load_report()["year"] == prior+1
    assert len(calls) == 2 and calls[-1] == (prior, 12, 1)
    assert any(f.read_text(encoding="utf8") == original for f in file.parent.glob(f"*.{prior}.*.json"))
    assert api.client.get(url, headers=admin).json() == value
    assert len(calls) == 2


def test_archive_survives_failed_read_then_upgrades_on_recovery(api, bravo, monkeypatch):
    prior, calls, admin = bravo
    file = report_path()
    old = live._aggregate_sales(year_rows(prior, [1,2]), prior, 1, 2, f"07:30 ngày 22/02/{prior}")
    key = live.report_digest({k: old[k] for k in ("year","labels","months")})
    path = file.with_name(f"{file.stem}.{prior}.{key}.json")
    path.write_text(json.dumps(old), encoding="utf8")
    url = f"{REPORT}?year={prior}"
    with monkeypatch.context() as m:
        def fail(*args, **kwargs):
            raise RuntimeError("not for display")
        m.setattr(live, "read_sales", fail)
        partial = api.client.get(url, headers=admin).json()
        assert partial["archive_incomplete"] and len(partial["report"]["months"]) == 2
        assert "not for display" not in str(partial)
    complete = api.client.get(url, headers=admin).json()
    assert not complete["archive_incomplete"] and len(complete["report"]["months"]) == 12
    assert path.is_file() and calls == [(prior,12,1)]
    assert api.client.get(f"/api/business/export?year={prior}&report_id={key}", headers=admin).status_code == 409
