from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.control_api import router
from backend.control_store import ControlStore

PASSWORD = "Example-Only-Password-2026"


@pytest.fixture
def api(tmp_path):
    store = ControlStore(tmp_path / "control.sqlite3")
    created = store.bootstrap_admin()
    app = FastAPI()
    app.state.control_store = store
    app.include_router(router)
    with TestClient(app) as client:
        yield client, store, created


def login_and_change(client, created):
    response = client.post("/api/auth/login", json={"username": created["user"]["username"], "password": created["temporary_password"]})
    assert response.status_code == 200
    session = response.json()
    initial = {"Authorization": "Bearer " + session["token"]}
    response = client.post("/api/auth/password", headers=initial, json={"current_password": created["temporary_password"], "new_password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_auth_forced_change_logout_and_no_cookie_fallback(api):
    client, store, created = api
    assert client.get("/api/plans").status_code == 401
    response = client.post("/api/auth/login", json={"username": "admin", "password": created["temporary_password"]})
    first = {"Authorization": "Bearer " + response.json()["token"]}
    assert client.get("/api/auth/me", headers=first).json()["must_change_password"]
    denied = client.get("/api/users", headers=first)
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    headers = login_and_change(client, created)
    assert client.get("/api/auth/me", headers=first).status_code == 401
    assert client.get("/api/users", headers=headers).status_code == 200
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    client.cookies.set("token", headers["Authorization"].split()[1])
    assert client.get("/api/plans").status_code == 401


def test_users_roles_scopes_and_plan_import_api(api):
    client, store, created = api
    admin_headers = login_and_change(client, created)
    body = {"username": "manager", "display_name": "Manager", "role": "manager", "terminals": ["cua_lo"]}
    created = client.post("/api/users", headers=admin_headers, json=body)
    assert created.status_code == 201 and "temporary_password" in created.json()
    manager_headers = login_and_change(client, created.json())
    assert client.get("/api/users", headers=manager_headers).status_code == 403
    plan = {"terminal": "cua_lo", "month": "2026-09", "metric": "tonnage", "amount": 10, "reference": "Internal planning document"}
    assert client.post("/api/plans", headers=manager_headers, json={**plan, "terminal": "ben_thuy"}).status_code == 403
    created = client.post("/api/plans/import", headers=manager_headers, json={"rows": [plan, {**plan, "metric": "teu"}]})
    assert created.status_code == 201 and created.json()["count"] == 2
    plan_id = created.json()["items"][0]["id"]
    assert client.post(f"/api/plans/{plan_id}/approve", headers=manager_headers).status_code == 422
    assert client.post(f"/api/plans/{plan_id}/approve", headers=manager_headers, json={'expected_revision': 1}).json()["status"] == "approved"
    assert client.get("/api/plans?terminal=ben_thuy", headers=manager_headers).status_code == 403
    assert client.get("/api/plans?period_type=voyage", headers=manager_headers).json()["total"] == 0
    assert client.get("/api/plans?period_type=month", headers=manager_headers).json()["total"] == 2
    assert client.patch("/api/users/2", headers=admin_headers, json={"is_active": False}).status_code == 200
    assert client.get("/api/plans", headers=manager_headers).status_code == 401


def test_login_uses_generic_errors_and_throttles(api):
    client, _, _ = api
    failures = [client.post("/api/auth/login", json={"username": "admin", "password": "incorrect-password"}) for _ in range(6)]
    assert [response.status_code for response in failures] == [401, 401, 401, 401, 401, 429]
    assert "incorrect-password" not in str([response.json() for response in failures])


@pytest.mark.parametrize("role", ["viewer", "manager"])
def test_spec_editor_is_explicit_scoped_logged_and_revocable(api, role, monkeypatch):
    client, store, created = api
    headers = login_and_change(client, created)
    monkeypatch.delenv("DASHBOARD_BUSINESS_READER_IDS", raising=False)
    body = {"username": "worker", "display_name": "Kinh doanh", "role": role,
            "terminals": ["cua_lo", "ben_thuy"], "business_spec_editor": True}
    result = client.post("/api/users", headers=headers, json=body)
    assert result.status_code == 201 and result.json()["user"]["business_spec_editor"] is True
    uid = result.json()["user"]["id"]
    url = f"/api/users/{uid}"
    employee = login_and_change(client, result.json())
    me = client.get("/api/auth/me", headers=employee).json()
    assert me["business_reader"] is True and me["business_spec_editor"] is True
    with store._db() as db:
        assert store._actor(db, me)["business_spec_editor"] is True
    assert client.patch(url, headers=employee, json={"business_spec_editor": True}).status_code == 403
    renamed = client.patch(url, headers=headers, json={"display_name": "Nhân viên"})
    assert renamed.json()["business_spec_editor"] is True
    assert client.get("/api/auth/me", headers=employee).status_code == 200
    revoked = client.patch(url, headers=headers, json={"business_spec_editor": False})
    assert revoked.json()["business_spec_editor"] is False
    assert client.get("/api/auth/me", headers=employee).status_code == 401
    with store._db() as db:
        assert store._actor(db, me)["business_spec_editor"] is False
    events = client.get(f"/api/admin/events?user_id={uid}", headers=headers).json()["items"]
    assert events[0]["before"]["business_spec_editor"] and not events[0]["after"]["business_spec_editor"]
    assert events[-1]["after"]["business_spec_editor"]
    login = client.post("/api/auth/login", json={"username": body["username"], "password": PASSWORD}).json()
    assert not login["user"].get("business_reader")
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(uid))
    token = {"Authorization": "Bearer " + login["token"]}
    reader = client.get("/api/auth/me", headers=token).json()
    assert reader["business_reader"] and not reader["business_spec_editor"]
    assert client.patch(url, headers=headers, json={"business_spec_editor": True}).json()["business_spec_editor"]
    assert client.get("/api/auth/me", headers=token).status_code == 401
    for terminals in (["cua_lo"], body["terminals"]):
        assert not client.patch(url, headers=headers, json={"terminals": terminals}).json()["business_spec_editor"]


@pytest.mark.parametrize(("alert_role", "terminals"), [
    ("operations", ["ben_thuy"]),
    ("business", ["cua_lo", "ben_thuy"]),
    ("leadership", ["cua_lo", "ben_thuy"]),
])
def test_alert_grant_is_explicit_logged_and_separate_from_plan_and_revenue_rights(
        api, monkeypatch, alert_role, terminals):
    client, store, created = api
    headers = login_and_change(client, created)
    monkeypatch.delenv("DASHBOARD_BUSINESS_READER_IDS", raising=False)
    body = {"username": "worker", "display_name": "Nhân viên", "role": "viewer",
            "terminals": terminals, "alert_role": alert_role}
    result = client.post("/api/users", headers=headers, json=body)
    assert result.status_code == 201 and result.json()["user"]["alert_role"] == alert_role
    employee = login_and_change(client, result.json())
    me = client.get("/api/auth/me", headers=employee).json()
    uid = me["id"]
    url = f"/api/users/{uid}"
    assert me["alert_role"] == alert_role and me["plan_permissions"] == []
    assert not me.get("business_reader") and not me["business_spec_editor"]
    assert client.patch(url, headers=employee, json={"alert_role": "none"}).status_code == 403
    renamed = client.patch(url, headers=headers, json={"display_name": "Tên mới"})
    assert renamed.json()["alert_role"] == alert_role
    assert client.get("/api/auth/me", headers=employee).status_code == 200
    revoked = client.patch(url, headers=headers, json={"alert_role": "none"})
    assert revoked.json()["alert_role"] == "none"
    assert client.get("/api/auth/me", headers=employee).status_code == 401
    with store._db() as db:
        assert store._actor(db, me)["alert_role"] == "none"
    events = client.get(f"/api/admin/events?user_id={uid}", headers=headers).json()["items"]
    assert events[0]["before"]["alert_role"] == alert_role and events[0]["after"]["alert_role"] == "none"
    assert events[-1]["after"]["alert_role"] == alert_role


def test_alert_role_validation_and_scope_changes(api):
    client, _, created = api
    headers = login_and_change(client, created)
    one, both = ["cua_lo"], ["cua_lo", "ben_thuy"]
    body = {"username": "kinhdoanh", "display_name": "Kinh doanh", "role": "viewer", "terminals": both}
    result = client.post("/api/users", headers=headers, json=body).json()["user"]
    assert result["alert_role"] == "none"
    url = f"/api/users/{result['id']}"
    for invalid in (
            {"alert_role": "operations"}, {"alert_role": "business", "terminals": one},
            {"alert_role": "leadership", "terminals": one}, {"alert_role": "business", "role": "admin"},
            {"alert_role": "admin"}, {"alert_role": True}, {"alert_role": None}):
        assert client.patch(url, headers=headers, json=invalid).status_code == 422
    assert client.patch(url, headers=headers, json={"alert_role": "business"}).json()["alert_role"] == "business"
    assert client.patch(url, headers=headers, json={"terminals": one}).json()["alert_role"] == "none"
    assert client.patch(url, headers=headers, json={"alert_role": "operations"}).json()["alert_role"] == "operations"
    moved = client.patch(url, headers=headers, json={"terminals": ["ben_thuy"]}).json()
    assert moved["terminals"] == ["ben_thuy"] and moved["alert_role"] == "operations"
    assert client.patch(url, headers=headers, json={"terminals": both}).json()["alert_role"] == "none"


def test_spec_grants_reject_partial_scope_admin_and_non_boolean_inputs(api):
    client, _, created = api
    headers = login_and_change(client, created)
    body = {"username": "employee", "display_name": "Nhân viên", "role": "viewer",
            "terminals": ["cua_lo", "ben_thuy"]}
    result = client.post("/api/users", headers=headers, json=body).json()
    assert result["user"]["business_spec_editor"] is False
    url = f"/api/users/{result['user']['id']}"
    for invalid in ({"business_spec_editor": True, "terminals": ["cua_lo"]},
                    {"business_spec_editor": True, "role": "admin"},
                    {"business_spec_editor": "false"}, {"business_spec_editor": 1}, {"business_spec_editor": None}):
        assert client.patch(url, headers=headers, json=invalid).status_code == 422
        new = {**body, "username": "invalid", **invalid}
        assert client.post("/api/users", headers=headers, json=new).status_code == 422


def test_extra_fields_cannot_assign_roles_or_browser_snapshot_totals(api):
    client, _, created = api
    headers = login_and_change(client, created)
    invalid = {"terminal": "cua_lo", "month": "2026-09", "metric": "tonnage", "amount": 1, "status": "approved", "approved_by": 1}
    assert client.post("/api/plans", headers=headers, json=invalid).status_code == 422
    assert client.get("/api/plans", headers=headers).json()["total"] == 0
    assert client.patch("/api/users/1", headers=headers, json={"password_hash": "fake"}).status_code == 422
