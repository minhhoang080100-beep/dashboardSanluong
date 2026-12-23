"""Synthetic year-end lifecycle and stale-source handling. No SQL Server connection."""
from datetime import date
import json
import sqlite3

import pytest

from backend import business_refresh as live
from backend.business_data import load_report, report_path, report_digest
from backend.business_files import save
from backend.business_files import report_lock
from test_business_api import api, REPORT, SPEC_SEARCH, SPECS, INVOICES
from test_business_history import bravo, year_rows
from test_business_refresh import line


ARCHIVE = "/api/business/archive"


def change(snapshot, action="reopen", **kw):
    return {**dict(action=action, reason="private archive reason", year=snapshot["report"]["year"],
                   report_id=snapshot["report"]["report_id"], revision=snapshot["year_state"]["revision"],
                   spec_revision=snapshot["spec_revision"]), **kw}


def _prior(api, year, headers):
    response = api.client.get(f"{REPORT}?year={year}", headers=headers)
    assert response.status_code == 200, response.text[:200]
    return response.json()


def test_archive_admin_guards_and_history_visibility(api, bravo, monkeypatch):
    year, calls, admin = bravo
    snapshot = _prior(api, year, admin)
    calls.clear()
    active = report_path().read_bytes()
    body = change(snapshot)
    assert api.client.post(ARCHIVE, json=body).status_code == 401
    for name in ("viewer", "manager", "local", "scoped"):
        assert api.client.post(ARCHIVE, headers=api.headers[name], json=body).status_code == 403
    for edits in (dict(reason="  "), dict(year=True), dict(action="unknown"), dict(foreign="private")):
        invalid = api.client.post(ARCHIVE, headers=admin, json={**body, **edits})
        assert invalid.status_code == 422 and "private" not in invalid.text
    for edits in (dict(year=year+1), dict(revision=9), dict(report_id="a"*64), dict(spec_revision="a"*64),
                  dict(action="refresh")):
        assert api.client.post(ARCHIVE, headers=admin, json={**body, **edits}).status_code == 409
    with report_lock(report_path()):
        assert api.client.post(ARCHIVE, headers=admin, json=body).status_code == 409
    opened = api.client.post(ARCHIVE, headers=admin, json=body)
    assert opened.status_code == 200 and opened.json()["open"]
    assert opened.headers["cache-control"] == "no-store"
    assert api.client.post(ARCHIVE, headers=admin, json=body).status_code == 409
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    viewer = _prior(api, year, api.headers["viewer"])
    assert not viewer["can_edit_specs"] and not viewer["year_state"]["can_manage"]
    assert "history" not in viewer["year_state"] and "private" not in str(viewer)
    assert not calls and active == report_path().read_bytes()


def test_late_invoice_no_silent_changes_close_and_reopen(api, bravo, monkeypatch):
    year, calls, admin = bravo
    initial = _prior(api, year, admin)
    before = {p: p.read_bytes() for p in report_path().parent.glob("*.json")}
    assert api.client.post(ARCHIVE, headers=admin, json=change(initial)).status_code == 200
    editing = _prior(api, year, admin)
    assert editing["can_edit_specs"] and not editing["can_manage"] and not editing["can_lookup_invoices"]
    rows = year_rows(year, range(1, 13))
    rows.append(line(20, doc=20, booked=date(year, 12, 29)))
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: rows)
    conflict = api.client.post(ARCHIVE, headers=admin, json=change(editing, "close"))
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "BUSINESS_YEAR_LATE_INVOICES"
    assert _prior(api, year, admin) == editing
    fresh = api.client.post(ARCHIVE, headers=admin, json=change(editing, "refresh"))
    assert fresh.status_code == 200 and fresh.json()["history"][0]["changed"]
    latest = _prior(api, year, admin)
    assert latest["report"]["months"][-1]["posted"]["docs"] == 2
    old_url = f"/api/business/export?year={year}&month=12&report_id=" + initial["report"]["report_id"]
    assert api.client.get(old_url, headers=admin).status_code == 409
    assert api.client.post(ARCHIVE, headers=admin, json=change(latest, "close")).status_code == 200
    closed = _prior(api, year, admin)
    assert not closed["can_edit_specs"] and not closed["year_state"]["open"]
    assert [r["action"] for r in closed["year_state"]["history"]] == ["close", "refresh", "reopen"]
    assert api.client.get(f"/api/business/export?year={year}&report_id="+latest["report"]["report_id"],
                          headers=admin).status_code == 200
    assert api.client.post(ARCHIVE, headers=admin, json=change(closed, "refresh")).status_code == 409
    assert api.client.post(ARCHIVE, headers=admin, json=change(closed)).status_code == 200
    assert all(p.read_bytes() == content for p, content in before.items())
    revisions = list(report_path().parent.glob("*.revision.json"))
    assert len(revisions) >= 2
    for path in revisions:
        contents = path.read_bytes()
        assert report_digest(json.loads(contents)) == path.name.split(".")[-3]
        with pytest.raises(FileExistsError):
            save(path, "must not replace this revision", replace=False)
        assert path.read_bytes() == contents
    with api.client.app.state.control_store._db(write=True) as db:
        for sql in ("DELETE FROM business_year_events", "UPDATE business_year_events SET reason='x'"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)


def test_editor_scope_stale_revision_and_locked_year(api, bravo, monkeypatch):
    year, calls, admin = bravo
    store = api.client.app.state.control_store
    with store._db(write=True) as db:
        db.execute("UPDATE users SET business_spec_editor=1 WHERE id=?", (api.ids["viewer"],))
    staff = api.headers["viewer"]

    def sales(y, last, first_month, **kw):
        data = year_rows(y, range(first_month, last+1))
        for r in data:
            r.invoice_number = str(r.doc)
        return data

    monkeypatch.setattr(live, "read_sales", sales)
    initial = _prior(api, year, admin)
    assert api.client.post(ARCHIVE, headers=admin, json=change(initial)).status_code == 200
    opened = _prior(api, year, admin)
    staff_copy = _prior(api, year, staff)
    assert staff_copy["can_edit_specs"] and not staff_copy["can_manage"] and not staff_copy["can_lookup_invoices"]
    assert api.client.post(ARCHIVE, headers=staff, json=change(opened, "close")).status_code == 403
    scope = dict(year=year, archive_revision=opened["year_state"]["revision"], month=1,
                 report_id=opened["report"]["report_id"])
    query = dict(scope, spec_revision=opened["spec_revision"])
    found = api.client.post(SPEC_SEARCH, headers=staff, json=query)
    assert found.status_code == 200, found.text[:120]
    row, = found.json()["lines"]
    update = dict(scope, option="white", selection=[dict(key=row["key"], version=0)])
    saved = api.client.post(SPECS, headers=staff, json=update)
    assert saved.status_code == 200 and saved.json()["saved"] == 1
    assert api.client.post(ARCHIVE, headers=admin, json=change(opened,"close")).status_code == 409
    updated = _prior(api, year, admin)
    assert updated["report"]["months"][0]["posted"]["goods_splits"] and updated["spec_revision"] != query["spec_revision"]
    assert api.client.post(ARCHIVE, headers=admin, json=change(updated,"close")).status_code == 200
    closed = _prior(api, year, admin)
    assert not _prior(api, year, staff)["can_edit_specs"]
    assert api.client.post(SPEC_SEARCH, headers=staff, json=query).status_code == 409
    assert api.client.post(SPECS, headers=staff, json=dict(update, archive_revision=closed["year_state"]["revision"])).status_code == 409
    assert api.client.post(ARCHIVE, headers=admin, json=change(closed)).status_code == 200
    assert api.client.post(SPEC_SEARCH, headers=staff, json=dict(query, spec_revision=updated["spec_revision"])).status_code == 409


def test_incomplete_source_keeps_last_year(api, bravo, monkeypatch):
    year, calls, admin = bravo
    first = _prior(api, year, admin)
    assert api.client.post(ARCHIVE, headers=admin, json=change(first)).status_code == 200
    opened = _prior(api, year, admin)
    for rows, status in (([], 404), (year_rows(year, (1, 2)), 409), (None, 503)):
        def sales(*a, **kw):
            if rows is None:
                raise ValueError("private internals")
            return rows
        monkeypatch.setattr(live, "read_sales", sales)
        error = api.client.post(ARCHIVE, headers=admin, json=change(opened, "refresh"))
        assert error.status_code == status and "private" not in error.text
        assert _prior(api, year, admin) == opened
    report = next(report_path().parent.glob("*.revision.json"))
    report.write_bytes(report_path().read_bytes())
    assert api.client.get(f"{REPORT}?year={year}", headers=admin).status_code == 503
    assert load_report()["year"] == year + 1


def test_409_expires_active_report_before_interval_without_refreshing_old_versions(api, bravo, monkeypatch):
    year, calls, admin = bravo
    current = load_report()
    extra = line(950, doc=950, booked=date(year+1,1,3))

    def sales(y, last, first_month, **kw):
        calls.append(y)
        return [*year_rows(y, range(first_month, last+1)), extra]

    monkeypatch.setattr(live, "read_sales", sales)
    response = api.client.post(INVOICES, headers=admin, json=dict(report_id=current["report_id"],month=1))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "BUSINESS_REPORT_CHANGED"
    assert load_report()["report_id"] == current["report_id"]
    fresh = api.client.get(REPORT, headers=admin).json()
    assert fresh["refresh_status"] == "updated" and fresh["report"]["months"][0]["posted"]["docs"] == 2
    assert api.client.post(INVOICES, headers=admin, json=dict(report_id=current["report_id"])).status_code == 409
    assert api.client.get(REPORT, headers=admin).json()["refresh_status"] == "current"
    assert calls == [year+1, year+1]


def test_initial_close_requires_complete_verified_source(api, bravo, monkeypatch):
    year, calls, admin = bravo
    initial = _prior(api, year, admin)
    assert not initial["year_state"]["open"] and not initial["year_state"]["revision"]
    assert api.client.post(ARCHIVE, headers=admin, json=change(initial,"close")).status_code == 200
    frozen = _prior(api, year, admin)
    assert not frozen["year_state"]["open"] and frozen["year_state"]["revision"] > 0
    assert api.client.post(ARCHIVE, headers=admin, json=change(frozen,"close")).status_code == 409
    monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES","0")
    assert api.client.post(ARCHIVE, headers=admin, json=change(frozen)).status_code == 409
    assert not _prior(api, year, admin)["year_state"]["can_manage"]


def test_reduced_count_must_match_second_read(api, bravo, monkeypatch):
    year, calls, admin = bravo
    fewer = year_rows(year, range(1,13))
    full = fewer + [line(90, doc=90, booked=date(year,12,31))]
    reads = iter([full, fewer, full, fewer, fewer])
    monkeypatch.setattr(live, "read_sales", lambda *a, **kw: next(reads))
    first = _prior(api, year, admin)
    assert api.client.post(ARCHIVE, headers=admin, json=change(first)).status_code == 200
    opened = _prior(api, year, admin)
    response = api.client.post(ARCHIVE, headers=admin, json=change(opened,"refresh"))
    assert response.status_code == 409 and response.json()["detail"]["code"] == "BUSINESS_ARCHIVE_UNSTABLE"
    assert _prior(api, year, admin) == opened
    assert api.client.post(ARCHIVE, headers=admin, json=change(opened,"refresh")).status_code == 200
    assert _prior(api, year, admin)["report"]["months"][-1]["posted"]["docs"] == 1


def test_invoice_line_fingerprint_change_expires_active_but_preserves_locked_archive(api, bravo, monkeypatch):
    year, calls, admin = bravo
    active = api.client.get(REPORT,headers=admin).json()
    assert active["refresh_due_at"].endswith("+07:00")
    prior = _prior(api,year,admin)
    assert prior["refresh_due_at"] is None
    assert api.client.post(ARCHIVE, headers=admin, json=change(prior)).status_code == 200
    opened = _prior(api,year,admin)

    def sales(y, last, first_month, **kw):
        rows = year_rows(y, range(first_month, last+1))
        rows[0].line = 999  # Reissued line identity, unchanged amounts and invoice number coverage.
        return rows

    monkeypatch.setattr(live,"read_sales",sales)
    def search(data, **kw):
        return api.client.post(SPEC_SEARCH,headers=admin,
                               json=dict(month=1, report_id=data["report"]["report_id"],
                                         spec_revision=data["spec_revision"], **kw))
    revision = opened["year_state"]["revision"]
    conflict = search(opened,year=year, archive_revision=revision)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "BUSINESS_ARCHIVE_OUTDATED"
    assert api.client.get(REPORT, headers=admin).json()["refresh_status"] == "current"
    assert search(active).status_code == 409
    fresh = api.client.get(REPORT, headers=admin).json()
    assert fresh["refresh_status"] == "updated"
    assert fresh["report"]["report_id"] != active["report"]["report_id"]
    assert fresh["report"]["months"] == active["report"]["months"]
    assert _prior(api,year,admin) == opened


def test_rollover_collision_blocks_replacement_until_snapshot_is_safe(api, bravo, monkeypatch):
    year, calls, admin = bravo
    earlier = live.read_prior_year(year, live.datetime.now(live.VIETNAM))
    target = report_path()
    bad = target.read_bytes()
    target.write_text(json.dumps(earlier), encoding="utf8")
    original = load_report()
    collision = target.with_name(f"{target.stem}.{year}.{original['report_id']}.json")
    collision.write_bytes(bad)
    assert live.refresh_if_due(original) == (original,"failed")
    assert load_report() == original
    assert collision.read_bytes() == bad
