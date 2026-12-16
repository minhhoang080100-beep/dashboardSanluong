"""Business routes with real bearer checks, a temporary ControlStore and synthetic data."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend import business_api, control_api
from backend.control_store import ControlStore


REPORT = "/api/business/report"
PROPOSALS = "/api/business/adjustments"
KEY = "a" * 64
PROPOSAL = dict(report_id=KEY, month=1, category="002", net=-100, vat=8,
                reason="private-reason", reference="private-reference")
DECISION = dict(report_id=KEY, decision="approved", note="private-review")


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHBOARD_BRAVO_REFRESH_MINUTES", raising=False)
    monkeypatch.setenv("DASHBOARD_BUSINESS_FILE", str(tmp_path / "never-created.json"))
    monkeypatch.delenv("DASHBOARD_BUSINESS_READER_IDS", raising=False)
    store = ControlStore(tmp_path / "control.sqlite3")
    all_sites = ["cua_lo", "ben_thuy"]
    headers, ids = {}, {}
    with store._db(write=True) as db:
        for name, role, scope in (("admin", "admin", all_sites), ("second", "admin", all_sites),
                                  ("scoped", "admin", ["cua_lo"]), ("viewer", "viewer", all_sites),
                                  ("manager", "manager", all_sites), ("local", "viewer", ["ben_thuy"])):
            user = store._insert_user(db, name, "private-" + name, role, scope, "synthetic-account")
            ids[name] = user["id"]
            db.execute("UPDATE users SET must_change_password=0 WHERE id=?", (user["id"],))
            row = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            token = store._session(db, row)["token"]
            headers[name] = {"Authorization": f"Bearer {token}"}
    app = FastAPI()
    app.state.control_store = store
    app.include_router(control_api.router)
    app.include_router(business_api.router)
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, headers=headers, ids=ids)


@pytest.fixture
def snapshot(monkeypatch):
    data = {"report_id": KEY, "labels": {"002": "Bốc xếp"}, "source": "bravo", "year": 2026,
            "months": [{"month": 1, "posted": {"docs": 1, "lines": 1, "byCode": {"002": {"cl": [100, 8]}}}}]}
    monkeypatch.setattr(business_api, "load_report", lambda: data.copy())
    return data


def test_only_authorized_report_reads_can_trigger_bravo(api, snapshot, monkeypatch):
    checks = []
    def check(data):
        checks.append(data)
        return data, "failed"
    monkeypatch.setattr(business_api, "refresh_if_due", check)
    client, headers = api.client, api.headers
    assert client.get(REPORT).status_code == 401
    for user in ("viewer", "manager", "scoped"):
        assert client.get(REPORT, headers=headers[user]).status_code == 403
    assert not checks
    response = client.get(REPORT, headers=headers["admin"])
    assert response.status_code == 200 and response.json()["refresh_status"] == "failed"
    assert response.json()["report"] == snapshot
    body = dict(PROPOSAL, month=2)
    assert client.post(PROPOSALS, headers=headers["admin"], json=body).status_code == 422
    assert checks == [snapshot]


def test_export_requires_access_and_pinned_result_without_refresh(api, snapshot, monkeypatch):
    headers, client = api.headers, api.client
    monkeypatch.setattr(business_api, "refresh_if_due", lambda *_: pytest.fail("export re-read SQL"))
    calls = []
    def build(data, mode, month):
        calls.append((mode, month, data["report_id"]))
        return b"PK-test"
    monkeypatch.setattr(business_api, "export_report", build)
    url = f"/api/business/export?report_id={KEY}"
    assert client.get(url).status_code == 401
    for name in ("scoped", "viewer", "manager"):
        assert client.get(url, headers=headers[name]).status_code == 403
    for query in ("&month=2", "&month=13", "&mode=other"):
        assert client.get(url + query, headers=headers["admin"]).status_code == 422
    assert client.get(url.replace(KEY, "b"*64), headers=headers["admin"]).status_code == 409
    assert not calls
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    response = client.get(url + "&month=1&mode=issued", headers=headers["viewer"])
    assert response.status_code == 200 and response.content == b"PK-test"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].endswith("spreadsheetml.sheet")
    assert "Bravo-2026-01-issued.xlsx" in response.headers["content-disposition"]
    assert calls == [("issued", 1, KEY)]


def test_new_invoice_in_different_month_preserves_previous_approval(api, snapshot):
    client, headers = api.client, api.headers
    url = propose(api)
    assert client.post(url, headers=headers["second"], json=DECISION).status_code == 200
    snapshot["months"].append(dict(snapshot["months"][0], month=2))
    snapshot["report_id"] = "b"*64
    response = client.get(REPORT, headers=headers["admin"]).json()
    previous, = response["adjustments"]
    assert previous["month"] == 1 and previous["report_id"] == "b"*64
    assert previous["status"] == "approved"


def propose(api, **changes):
    response = api.client.post(PROPOSALS, headers=api.headers["admin"], json={**PROPOSAL, **changes})
    assert response.status_code == 201
    assert response.json()["status"] == "pending"
    return f"{PROPOSALS}/{response.json()['id']}/decision"


def test_missing_report_is_only_disclosed_after_authorization(api, monkeypatch):
    client, headers = api.client, api.headers
    assert client.get(REPORT).status_code == 401
    assert client.post(PROPOSALS, json=PROPOSAL).status_code == 401
    for name in ("viewer", "manager", "scoped", "local"):
        assert client.get(REPORT, headers=headers[name]).status_code == 403
        assert client.post(PROPOSALS, headers=headers[name], json=PROPOSAL).status_code == 403
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", f"{api.ids['local']}, {api.ids['viewer']}")
    assert client.get(REPORT, headers=headers["local"]).status_code == 403
    for name in ("admin", "viewer"):
        response = client.get(REPORT, headers=headers[name])
        assert response.status_code == 503 and response.json()["detail"]["code"] == "BUSINESS_REPORT_MISSING"
        assert "never-created" not in response.text


def test_only_other_full_admin_can_review_and_a_final_decision_cannot_change(api, snapshot):
    client, headers = api.client, api.headers
    url = propose(api)
    report = client.get(REPORT, headers=headers["admin"]).json()
    assert report["can_manage"] and report["report"] == snapshot
    assert report["adjustments"][0]["created_by"] == api.ids["admin"]
    for name in ("admin", "scoped", "viewer", "manager"):
        assert client.post(url, headers=headers[name], json=DECISION).status_code == 403
    response = client.post(url, headers=headers["second"], json=DECISION)
    assert response.status_code == 200 and response.json()["status"] == "approved"
    assert response.json()["reviewed_by"] == api.ids["second"]
    assert client.post(url, headers=headers["second"], json=DECISION).status_code == 409
    assert client.get(REPORT, headers=headers["admin"]).json()["adjustments"] == [response.json()]


@pytest.mark.parametrize("name", ["viewer", "manager"])
def test_designated_reader_only_sees_approved_amounts_and_access_is_revocable(api, snapshot, monkeypatch, name):
    client, headers = api.client, api.headers
    reader = headers[name]
    approved, rejected, pending = propose(api), propose(api, net=120), propose(api, net=50)
    assert client.post(approved, headers=headers["second"], json=DECISION).status_code == 200
    assert client.post(rejected, headers=headers["second"],
                       json={**DECISION, "decision": "rejected"}).status_code == 200
    assert client.get(REPORT, headers=reader).status_code == 403
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", f"999, {api.ids[name]} ")
    assert client.get("/api/auth/me", headers=reader).json()["business_reader"] is True
    response = client.get(REPORT, headers=reader)
    assert response.status_code == 200 and "private-" not in response.text
    assert not response.json()["can_manage"]
    assert response.json()["adjustments"] == [
        {"status": "approved", "month": 1, "category": "002", "net": -100, "vat": 8}]
    assert client.post(PROPOSALS, headers=reader, json=PROPOSAL).status_code == 403
    assert client.post(pending, headers=reader, json=DECISION).status_code == 403
    monkeypatch.delenv("DASHBOARD_BUSINESS_READER_IDS")
    assert not client.get("/api/auth/me", headers=reader).json().get("business_reader")
    assert client.get(REPORT, headers=reader).status_code == 403
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids[name]))
    assert client.post("/api/auth/logout", headers=reader).status_code == 200
    assert client.get(REPORT, headers=reader).status_code == 401


@pytest.mark.parametrize("name, change", [
    ("viewer", {"terminals": ["cua_lo"]}), ("second", {"role": "manager"}),
])
def test_reducing_access_revokes_existing_read_and_review_sessions(api, snapshot, monkeypatch, name, change):
    client, headers = api.client, api.headers
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    url = propose(api)
    assert client.get(REPORT, headers=headers[name]).status_code == 200
    response = client.patch(f"/api/users/{api.ids[name]}", headers=headers["admin"], json=change)
    assert response.status_code == 200
    assert client.get(REPORT, headers=headers[name]).status_code == 401
    assert client.post(url, headers=headers[name], json=DECISION).status_code == 401


def test_stale_report_cannot_create_or_decide_and_other_reports_have_separate_history(api, snapshot):
    client, headers = api.client, api.headers
    url = propose(api)
    snapshot["report_id"] = "b" * 64
    snapshot["months"][0]["posted"]["byCode"]["002"]["cl"][0] += 1
    for endpoint, actor, body in ((PROPOSALS, "admin", PROPOSAL), (url, "second", DECISION)):
        response = client.post(endpoint, headers=headers[actor], json=body)
        assert response.status_code == 409 and response.json()["detail"]["code"] == "BUSINESS_REPORT_CHANGED"
    assert client.get(REPORT, headers=headers["admin"]).json()["adjustments"] == []
    forged = {**DECISION, "report_id": snapshot["report_id"]}
    assert client.post(url, headers=headers["second"], json=forged).status_code == 404
    snapshot["report_id"] = KEY
    snapshot["months"][0]["posted"]["byCode"]["002"]["cl"][0] -= 1
    original, = client.get(REPORT, headers=headers["second"]).json()["adjustments"]
    assert original["status"] == "pending"


@pytest.mark.parametrize("changes", [
    {"month": 2}, {"category": "003"}, {"report_id": "wrong"}, {"net": "100"},
    {"net": True}, {"vat": 10**12 + 1}, {"status": "approved"}, {"created_by": 1},
])
def test_invalid_period_category_amount_or_forged_fields_cannot_create_proposals(api, snapshot, changes):
    admin = api.headers["admin"]
    assert api.client.post(PROPOSALS, headers=admin, json={**PROPOSAL, **changes}).status_code == 422
    assert api.client.get(REPORT, headers=admin).json()["adjustments"] == []
