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


def test_revenue_catalog_is_outside_source_report_and_uses_full_names(api, snapshot):
    snapshot["months"][0]["posted"]["audit"] = {
        "goods": {"Quặng": {}, "Quặng sắt": {}, "NPK": {}, "NPK bao 50kg": {}},
    }
    body = api.client.get(REPORT, headers=api.headers["admin"]).json()
    assert body["report"] == snapshot
    catalog = body["goods_catalog"]
    assert catalog["types"]["Hàng bao"] == ["Phân bón"]
    paths = {row["source"]: row["group"] for row in catalog["entries"]}
    assert paths == {"Quặng": "Chờ xác nhận", "Quặng sắt": "Hàng rời",
                     "NPK": "Chờ xác nhận", "NPK bao 50kg": "Hàng bao"}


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


INVOICES = "/api/business/invoices/search"


@pytest.fixture
def invoices(monkeypatch):
    from datetime import date
    from decimal import Decimal

    from backend import business_refresh
    from backend.bravo.cargo import SalesLine, SERVICE_GROUP

    for key in ("BRAVO_TRUST_CERTIFICATE", "RAILWAY_SERVICE_ID", "RAILWAY_DEPLOYMENT_ID"):
        monkeypatch.delenv(key, raising=False)

    def line(i, **changes):
        base = dict(doc=i, copies=1, booked=date(2026, 1, i), invoice_status=1, gross_weight=None,
                    invoice_number=f"{i:06}", matching_reference=0, gross=108, subtotal=100, vat=8,
                    line=i, account="51131", category="002", amount=100, tax=8, service=900,
                    service_name="Bốc xếp xe - tàu", canteen=0, uom="Tấn", qty=Decimal("1.25"),
                    commodity=2118, cargo_name="Quặng", cargo_source=None)
        return SalesLine(**{**base, **changes})

    rows = [
        line(1, commodity=None, cargo_name="", cargo_issue="unmatched", gross=209, subtotal=200, vat=17),
        line(1, line=99, service_name="private-out-of-scope", account="99999",
             gross=209, subtotal=200, vat=17),
        line(2, invoice_number=None, matching_reference=1, invoice_status=0, commodity=None,
             cargo_name="", cargo_issue="values", qty=None),
        line(3, cargo_source="service", commodity=None, cargo_name=SERVICE_GROUP,
             uom="Lần", service_name="Phí buộc dây", category="010"),
        line(4, cargo_source="inferred", invoice_status=3, account="51132"),
        line(5, cargo_source="alias", cargo_name="Gỗ viên nén"),
        *(line(i) for i in range(6, 22)),
        line(22, booked=date(2026, 2, 1), invoice_status=4, invoice_number="private data"),
    ]
    report = business_refresh._aggregate_sales(rows, 2026, 1, 2, "00:00 ngày 02/02/2026")
    report["report_id"] = business_api.report_digest({k: report[k] for k in ("year", "labels", "months")})
    calls = []
    documents = {2: ("987654321", "TEST/ABC"), 3: ("987654321", "TEST/XYZ")}

    def fetch(year, last, **kw):
        calls.append((year, last, kw))
        selected = [r for r in rows if kw["first_month"] <= r.booked.month <= last]
        if "document" in kw:
            return [r._replace(document_match=documents.get(r.doc) == kw["document"]) for r in selected]
        return selected

    monkeypatch.setattr(business_api, "load_report", lambda: report.copy())
    monkeypatch.setattr(business_refresh, "read_sales", fetch)
    for key in ("SERVER", "USER", "PASSWORD"):
        monkeypatch.setenv("BRAVO_" + key, "private-test-only")
    return SimpleNamespace(rows=rows, body={"report_id": report["report_id"]}, calls=calls, documents=documents)


def test_invoice_pages_are_only_for_full_admin_and_verify_month(api, invoices, monkeypatch):
    client, headers = api.client, api.headers
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    assert client.post(INVOICES, json=invoices.body).status_code == 401
    for role in ("viewer", "scoped", "manager"):
        assert client.post(INVOICES, json=invoices.body, headers=headers[role]).status_code == 403
    for role in ("viewer", "admin"):
        report = client.get(REPORT, headers=headers[role]).json()
        assert report["can_lookup_invoices"] == (role == "admin")
        assert "private" not in str(report) and "invoice_number" not in str(report)
    for query in ({"month": 3}, {"month": "1"}, {"page": 2}, {"classification": "invalid"},
                  {"number": "x%"}, {"mode": "x"}, {"limit": 1000}, {"status": 1}):
        res = client.post(INVOICES, json={**invoices.body, **query}, headers=headers["admin"])
        assert res.status_code == 422
    assert client.post(INVOICES, json={"report_id": KEY}, headers=headers["admin"]).status_code == 409
    assert not invoices.calls
    monkeypatch.setenv("BRAVO_TRUST_CERTIFICATE", "1")
    res = client.post(INVOICES, json=dict(invoices.body, month=1, classification="unknown"), headers=headers["admin"])
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert invoices.calls == [(2026, 1, dict(first_month=1, unattended=True, trust_certificate=False,
                                             timeout_seconds=18))]
    assert res.json()["total"] == 2
    a, b = res.json()["lines"]
    assert a["number"] is None and a["quantity"] is None and b["vat_mismatch"]
    assert (a["reason"], b["reason"]) == ("values", "unmatched")
    assert res.json()["review_summary"]["all"] == {"lines": 2, "net": 200, "vat": 16}
    assert not ({"doc", "line", "gross", "account", "matching_reference"} & set(a))
    assert "private" not in res.text


@pytest.mark.parametrize("opt_in,service,deployment,expected", [
    ("1", "dashboard", "deployment", True),
    ("0", "dashboard", "deployment", False),
    ("1", "dashboard", "", False),
    ("1", "", "deployment", False),
    ("1", "", "", False),
])
def test_invoice_and_aggregate_tls_policy(invoices, monkeypatch, opt_in, service, deployment, expected):
    from datetime import datetime
    from backend import business_refresh

    monkeypatch.setenv("BRAVO_TRUST_CERTIFICATE", opt_in)
    monkeypatch.setenv("RAILWAY_SERVICE_ID", service)
    monkeypatch.setenv("RAILWAY_DEPLOYMENT_ID", deployment)
    report = business_refresh._read_year(datetime(2026, 2, 28))
    business_refresh.read_invoice_period(report, 2)
    assert [(args["first_month"], args["trust_certificate"]) for _, _, args in invoices.calls] == [
        (1, expected), (2, expected)]


def test_invoice_search_never_uses_other_references_or_invalid_numbers(api, invoices):
    def search(**query):
        response = api.client.post(INVOICES, json={**invoices.body, **query}, headers=api.headers["admin"])
        assert response.status_code == 200
        return response.json()

    # A matching attachment is not an electronic invoice number.
    assert search(month=1, number="2")["lines"] == []
    assert search(month=1, number="0000")["lines"] == []
    assert search(month=1, number="", classification="unknown")["lines"][0]["number"] is None
    february = search(month=2)
    assert february["total"] == 1 and february["lines"][0]["number"] is None
    assert "private" not in str(february)


def test_document_requires_both_fields_and_full_admin(api, invoices, monkeypatch, caplog):
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    body = dict(invoices.body, document_number="987654321", document_serial="TEST/ABC")
    assert api.client.post(INVOICES, json=body).status_code == 401
    for role in ("viewer", "manager", "scoped"):
        assert api.client.post(INVOICES, json=body, headers=api.headers[role]).status_code == 403
    invalid = [dict(number="001"), {"document_number": ""}, {"document_serial": ""}]
    for field in ("document_number", "document_serial"):
        invalid.extend({field: v} for v in (None, 987654321, False, " 987654321", "987654321 ",
                                             "9" * 21, "９８７６５４３２１", "987654321\n"))
    invalid.extend(dict(document_number=v) for v in ("000", "987654321.0", "+987654321"))
    invalid.extend(dict(document_serial=v) for v in ("TEST/ABC%", "TEST ABC", "TEST*ABC"))
    requests = [dict(document_number="987654321", document_serial="TEST/ABC"), [body]]
    requests.extend({**invoices.body, **fields} for fields in (
        {"document_number": ""}, {"document_serial": ""}, {"document_number": "", "document_serial": ""},
    ))
    requests.extend({**body, **overrides} for overrides in invalid)
    for payload in requests:
        response = api.client.post(INVOICES, json=payload, headers=api.headers["admin"])
        assert response.status_code == 422
        assert "987654321" not in response.text and "TEST/ABC" not in response.text
    assert not invoices.calls and "987654321" not in caplog.text and "TEST/ABC" not in caplog.text


def test_document_search_keeps_projection_revision_and_period_checks(api, invoices, caplog):
    def search(**query):
        response = api.client.post(INVOICES, json={**invoices.body, **query}, headers=api.headers["admin"])
        assert "987654321" not in response.text and "TEST/" not in response.text
        return response

    target = dict(document_number="987654321", document_serial="TEST/ABC")
    regular = search().json()
    assert search(number="").json() == regular
    assert search(number="987654321").json()["total"] == 0
    result = search(**target)
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert result.json()["lines"] == search(classification="unknown").json()["lines"][:1]
    assert result.json()["total"] == 1 and result.json()["lines"][0]["number"] is None
    assert search(document_number="000987654321", document_serial="test/abc").json() == result.json()
    assert search(document_number="987654321", document_serial="TEST/XYZ").json()["lines"][0]["number"] == "000003"
    assert search(**target, mode="issued").json()["total"] == 0
    assert search(**target, classification="direct").json()["total"] == 0
    empty = search(**target, month=2).json()
    assert empty["total"] == 0
    for change in (dict(document_number="9" * 20), dict(document_serial="OTHER")):
        changed = search(**{**target, **change}, month=2, revision=empty["revision"])
        assert changed.status_code == 409 and changed.json()["detail"]["code"] == "INVOICE_DETAILS_CHANGED"
    # A corrected header may leave all aggregates identical but remove the hit.
    invoices.documents[2] = ("987654321", "OTHER")
    assert search(**target, revision=result.json()["revision"]).status_code == 409
    invoices.documents[2] = ("987654321", "TEST/ABC")
    report = api.client.get(REPORT, headers=api.headers["admin"]).text
    assert "987654321" not in report + caplog.text and "TEST/" not in report + caplog.text
    # Even a change outside the requested document invalidates the period.
    invoices.rows[-2] = invoices.rows[-2]._replace(gross=107, subtotal=99, amount=99)
    assert search(**target, month=1).status_code == 409


def test_document_collision_precedes_classification_and_status(api, invoices):
    invoices.documents[22] = invoices.documents[2]
    body = dict(invoices.body, document_number="987654321", document_serial="TEST/ABC")
    for extra in ({}, {"classification": "unknown"}, {"mode": "issued"}):
        res = api.client.post(INVOICES, json={**body, **extra}, headers=api.headers["admin"])
        assert res.status_code == 409 and res.json()["detail"]["code"] == "AMBIGUOUS_DOCUMENT"
        assert "987654321" not in res.text and "TEST/ABC" not in res.text
    res = api.client.post(INVOICES, json=dict(body, month=1), headers=api.headers["admin"])
    assert res.status_code == 200 and res.json()["total"] == 1


def test_missing_lines_match_report_and_preserve_signed_values(api, invoices, monkeypatch):
    from backend import business_refresh

    # Include an adjustment on a different account within the same invoice.
    original = invoices.rows[2]._replace(subtotal=80, gross=86, vat=6)
    correction = original._replace(line=100, account="51132", amount=-20, tax=-2)
    invoices.rows[2:3] = [original, correction]
    report = business_refresh._aggregate_sales(invoices.rows, 2026, 1, 2, "00:00 ngày 02/02/2026")
    report["report_id"] = KEY
    monkeypatch.setattr(business_api, "load_report", lambda: report)
    for mode in ("posted", "issued"):
        body = dict(report_id=KEY, classification="unknown", month=1, mode=mode)
        response = api.client.post(INVOICES, headers=api.headers["admin"], json=body)
        assert response.status_code == 200
        result = response.json()
        goods = report["months"][0][mode]["audit"]["goods"][""]
        assert result["total"] == goods["lines"] == len(result["lines"])
        for key in ("net", "vat"):
            assert sum(r[key] for r in result["lines"]) == goods[key]
        if mode == "posted":
            assert [(r["unit"], r["net"]) for r in result["lines"]] == [
                ("cl", 100), ("bt", -20), ("cl", 100)]


def test_invoice_search_suppresses_lines_when_the_snapshot_changes_mid_read(api, invoices, monkeypatch):
    report = business_api.load_report()
    versions = iter([report, dict(report, report_id=KEY)])
    monkeypatch.setattr(business_api, "load_report", lambda: next(versions))
    response = api.client.post(INVOICES, headers=api.headers["admin"], json=invoices.body)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "BUSINESS_REPORT_CHANGED"
    assert "lines" not in response.json()


@pytest.mark.parametrize("query,count", [
    ({"mode": "issued"}, 20), ({"mode": "issued", "classification": "unknown"}, 1),
    ({"number": "1"}, 1), ({"number": "00000001"}, 1), ({"number": "99"}, 0),
    ({"classification": "inferred"}, 1), ({"classification": "service"}, 1),
    ({"classification": "alias"}, 1), ({"classification": "direct"}, 17),
])
def test_invoice_search_intersection(api, invoices, query, count):
    res = api.client.post(INVOICES, json={**invoices.body, **query}, headers=api.headers["admin"])
    assert res.status_code == 200 and res.json()["total"] == count
    assert len(res.json()["lines"]) == count
    assert "private" not in res.text
    for line in res.json()["lines"]:
        if "classification" in query:
            assert line["classification"] == query["classification"]
        if query.get("mode") == "issued":
            assert line["status"] in (1, 3)


def test_invoice_review_groups_preserve_adjustments_and_vat_and_pin_other_pages(invoices, monkeypatch):
    from decimal import Decimal

    monkeypatch.setattr(business_api, "_PAGE_SIZE", 1)
    rows = [invoices.rows[0]._replace(doc=i, line=i, amount=net, tax=tax, qty=qty, cargo_issue=reason)
            for i, (net, tax, qty, reason) in enumerate([
                (0, 9, 0, "adjustment"), (0, -4, 0, "values"), (0, 0, 0, "values"),
                (0, 0, None, "values"), (-30, -3, 1, "adjustment"), (100, 8, Decimal("1.2"), "unmatched"),
                (20, 1, 1, "ambiguous"), (15, 0, 1, "status"),
            ], start=1)]

    def page(**query):
        body = business_api.InvoiceSearch(**invoices.body, classification="unknown", **query)
        return business_api._invoice_page(body, rows)

    first = page(review_group="vat_only")
    assert first["pages"] == first["total"] == 2
    assert first["lines"][0]["reason"] == "adjustment"
    assert first["lines"][0]["review_group"] == "vat_only"
    summary = first["review_summary"]
    assert summary["all"] == {"lines": 8, "net": 105, "vat": 11}
    assert summary["vat_only"] == {"lines": 2, "net": 0, "vat": 5}
    assert summary["zero"]["lines"] == summary["values"]["lines"] == 1
    assert summary["adjustment"]["net"] == -30
    for key, value in summary["all"].items():
        assert sum(bucket[key] for group, bucket in summary.items() if group != "all") == value
    next_page = dict(page=2, revision=first["revision"], review_group="vat_only")
    assert page(**next_page)["lines"][0]["vat"] == -4
    with pytest.raises(business_api.ControlError):
        page(page=2, revision=first["revision"], review_group="zero")
    rows[-1] = rows[-1]._replace(tax=15)
    with pytest.raises(business_api.ControlError):
        page(**next_page)


def test_invoice_review_group_is_limited_to_unknown_and_current_filters(api, invoices):
    def search(**query):
        return api.client.post(INVOICES, json={**invoices.body, **query}, headers=api.headers["admin"])

    assert search(review_group="zero").status_code == 422
    assert search(classification="unknown", review_group="invalid").status_code == 422
    assert not invoices.calls
    result = search(classification="unknown", review_group="unmatched", number="000001").json()
    assert result["total"] == result["review_summary"]["all"]["lines"] == 1
    assert "values" not in result["review_summary"]
    assert "review_summary" not in search().json()


def test_invoice_service_and_review_key_lookup(api, invoices, monkeypatch):
    from backend.bravo import invoices as detail

    def search(**query):
        return api.client.post(INVOICES, json={**invoices.body, **query}, headers=api.headers["admin"])

    for invalid in ([], [True], ["900"], [0], [-1], [900.0], [2**31], [900]*21, "900"):
        assert search(service_ids=invalid).status_code == 422
    key = business_api.report_digest(["Bravo-HD", 2026, "2", "2"])[:12].upper()
    for ref in (None, "", "a"*11, "z"*12, key+"0"):
        assert search(line_ref=ref).status_code == 422
    assert search(line_ref=key, number="2").status_code == 422
    assert search(line_ref=key, document_number="987654321", document_serial="TEST/ABC").status_code == 422
    assert not invoices.calls
    body = dict(invoices.body, line_ref=key)
    assert api.client.post(INVOICES, json=body, headers=api.headers["viewer"]).status_code == 403
    result = search(line_ref=key.lower(), service_ids=[900, 871]).json()
    assert result["total"] == 1 and result["lines"][0]["line_ref"] == key
    assert result["lines"][0]["ordinal"] == 1 and result["lines"][0]["service_id"] == 900
    assert search(line_ref=key, mode="issued").json()["total"] == 0
    assert search(line_ref=key, month=2).json()["total"] == 0
    assert search(line_ref=key, service_ids=[871]).json()["total"] == 0
    assert search(service_ids=[871], classification="unknown").json()["review_summary"] == {}
    first = search(service_ids=[900, 871]).json()
    second = dict(page=2, revision=first["revision"])
    assert search(**second, service_ids=[871, 900, 871]).status_code == 200
    assert search(**second, service_ids=[900]).status_code == 409
    monkeypatch.setattr(detail, "line_key", lambda line: key.lower() + "a"*52)
    assert search(line_ref=key).status_code == 409


def test_service_filter_does_not_renumber_lines_or_recalculate_invoice_vat(invoices):
    first = invoices.rows[0]._replace(account="99999", service=466, vat=16)
    second = first._replace(account="51131", service=871, line=78)
    third = invoices.rows[2]._replace(service=1938)
    body = business_api.InvoiceSearch(**invoices.body, classification="unknown", service_ids=[871, 1938])
    paged = business_api._invoice_page(body, [first, second, third, invoices.rows[4]])
    assert paged["review_summary"]["all"] == {"lines": 2, "net": 200, "vat": 16}
    assert paged["total"] == 2
    line = next(r for r in paged["lines"] if r["service_id"] == 871)
    assert line["ordinal"] == 2 and not line["vat_mismatch"]
    assert line["line_ref"] == business_api.report_digest(["Bravo-HD", 2026, "1", "78"])[:12].upper()


def test_invoice_page_revision_and_source_drift(api, invoices):
    def search(**query):
        return api.client.post(INVOICES, json={**invoices.body, **query}, headers=api.headers["admin"])

    first = search().json()
    assert first["total"] == 22 and first["pages"] == 2 and len(first["lines"]) == 20
    page = dict(page=2, revision=first["revision"])
    second = search(**page).json()
    assert [row["number"] for row in second["lines"]] == [None, "000001"]
    assert search(**page, mode="issued").status_code == 409
    # A change on page one must invalidate page two as well, even if totals stay the same.
    invoices.rows[-2] = invoices.rows[-2]._replace(invoice_number="ABC-21")
    assert search(**page).status_code == 409
    invoices.rows[-2] = invoices.rows[-2]._replace(invoice_number="000021")
    invoices.rows[2] = invoices.rows[2]._replace(service_name="new label")
    assert search(**page).status_code == 409
    assert search().status_code == 200
    invoices.rows[2] = invoices.rows[2]._replace(gross=107, subtotal=99, amount=99)
    assert search().status_code == 409


def test_invoice_disabled_sql_fault_and_busy_are_safe(api, invoices, monkeypatch, caplog):
    def lookup():
        return api.client.post(INVOICES, json=invoices.body, headers=api.headers["admin"])

    with business_api._lookup_slot:
        assert lookup().status_code == 429
    with monkeypatch.context() as settings:
        settings.delenv("BRAVO_SERVER")
        assert lookup().status_code == 503
        report = api.client.get(REPORT, headers=api.headers["admin"]).json()
        assert not report["can_lookup_invoices"] and report["report"]["months"]
    assert not invoices.calls

    def fail(*args):
        raise RuntimeError("private-error")

    monkeypatch.setattr(business_api, "read_invoice_period", fail)
    response = lookup()
    assert response.status_code == 503 and "private" not in response.text and "private" not in caplog.text


SPECS = "/api/business/goods/specs"
SPEC_SEARCH = SPECS + "/search"


@pytest.fixture
def spec_data(api, invoices, monkeypatch):
    """One two-line issued bill, plus an unissued line of the same cargo in February."""
    from datetime import datetime
    import json

    from backend import business_data, business_refresh

    first = invoices.rows[-2]._replace(cargo_name="KALY", subtotal=135, vat=11, gross=146)
    invoices.rows[-2:-1] = [first, first._replace(line=101, amount=35, tax=3, uom="Lần", service=901)]
    invoices.rows[-1] = invoices.rows[-1]._replace(cargo_name="KALY")
    monkeypatch.setattr(business_api, "load_report", business_data.load_report)

    def refresh():
        report = business_refresh._read_year(datetime(2026, 2, 2))
        business_data.report_path().write_text(json.dumps(report), encoding="utf-8")
        return business_data.load_report()

    report = refresh()
    invoices.calls.clear()
    admin = api.headers["admin"]
    snapshot = api.client.get(REPORT, headers=admin).json()
    assert snapshot["can_edit_specs"] and snapshot["spec_ready"]
    assert "spec_index" not in snapshot["report"]
    query = dict(report_id=report["report_id"], spec_revision=snapshot["spec_revision"], month=1, source="KALY")
    return SimpleNamespace(report=report, refresh=refresh, query=query, admin=admin)


def _spec_lines(api, data, **changes):
    response = api.client.post(SPEC_SEARCH, headers=data.admin, json={**data.query, **changes})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "private-out-of-scope" not in response.text and "fingerprint" not in response.text
    return response.json()["lines"]


def _spec_update(data, *lines, option="bag25", **changes):
    selection = [dict(key=row["key"], version=row["version"]) for row in lines]
    return dict(report_id=data.query["report_id"], selection=selection, option=option, **changes)


def test_spec_editor_can_classify_without_invoice_or_adjustment_privileges(api, spec_data, invoices, monkeypatch):
    client, headers = api.client, api.headers
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    assert not client.get(REPORT, headers=headers["viewer"]).json()["can_edit_specs"]
    for url, body in ((SPEC_SEARCH, spec_data.query), (SPECS, _spec_update(spec_data, dict(key=KEY, version=0)))):
        assert client.post(url, json=body).status_code == 401
        for role in ("scoped", "viewer", "manager", "local"):
            assert client.post(url, headers=headers[role], json=body).status_code == 403
    assert not invoices.calls

    store = client.app.state.control_store
    with store._db(write=True) as db:
        employee = store._insert_user(db, "staff", "Kinh doanh", "viewer", ["cua_lo", "ben_thuy"],
                                      "synthetic-account", business_spec_editor=True)
        db.execute("UPDATE users SET must_change_password=0 WHERE id=?", (employee["id"],))
        row = db.execute("SELECT * FROM users WHERE id=?", (employee["id"],)).fetchone()
        staff = {"Authorization": "Bearer " + store._session(db, row)["token"]}
    report = client.get(REPORT, headers=staff).json()
    assert report["can_edit_specs"] and not report["can_manage"] and not report["can_lookup_invoices"]
    assert client.post(INVOICES, headers=staff, json=invoices.body).status_code == 403
    assert client.post(PROPOSALS, headers=staff, json=PROPOSAL).status_code == 403
    found = client.post(SPEC_SEARCH, headers=staff, json=spec_data.query).json()
    assert "bag25" in {item["code"] for item in found["options"]["KALY"]}
    update = _spec_update(spec_data, *found["lines"], note="private-note")
    saved = client.post(SPECS, headers=staff, json=update)
    assert saved.status_code == 200 and saved.json()["saved"] == 2
    assert saved.headers["cache-control"] == "no-store"
    result = client.get(REPORT, headers=headers["viewer"])
    assert "private-note" not in result.text and "spec_index" not in result.text
    assert result.json()["report"] == saved.json()["report"]
    assert client.patch(f"/api/users/{employee['id']}", headers=headers["admin"],
                        json={"business_spec_editor": False}).status_code == 200
    assert client.post(SPECS, headers=staff, json=update).status_code == 401


def test_spec_splits_only_selected_invoice_line_and_pins_workbook(api, spec_data, invoices):
    from io import BytesIO
    from openpyxl import load_workbook

    first, other = _spec_lines(api, spec_data, number="21")
    assert first["number"] == other["number"] and first["key"] != other["key"]
    original = spec_data.report
    before = len(invoices.calls)
    saved = api.client.post(SPECS, headers=spec_data.admin,
                            json=_spec_update(spec_data, first, month=1, view={"source": "KALY"})).json()
    assert len(invoices.calls) == before + 1
    assert saved["result"]["spec_revision"] == saved["spec_revision"]
    assert saved["result"]["lines"] == [other]
    assert saved["saved"] == 1 and saved["spec_revision"] != spec_data.query["spec_revision"]
    assert saved["report"]["months"][1] == original["months"][1]
    for mode in ("posted", "issued"):
        current = saved["report"]["months"][0][mode].copy()
        assert current.pop("goods_splits") == {"KALY": [
            dict(group="Hàng bao", type="Phân bón", lines=1, net=100, vat=8, tonQty=1.25),
            dict(group="Chờ xác nhận", type="Phân bón chưa rõ quy cách", lines=1, net=35, vat=3, tonQty=None),
        ]}
        assert current == original["months"][0][mode]
    assert business_api.load_report() == original
    export = f"/api/business/export?report_id={original['report_id']}&month=1&spec_revision="
    stale = api.client.get(export + spec_data.query["spec_revision"], headers=spec_data.admin)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "GOODS_SPEC_CHANGED"
    file = api.client.get(export + saved["spec_revision"], headers=spec_data.admin)
    assert file.status_code == 200
    sheet = load_workbook(BytesIO(file.content))["DT mặt hàng"]
    assert [(r[0], r[4]) for r in sheet.values if r[2] == "KALY"] == [("Hàng bao", 100), ("Chờ xác nhận", 35)]


def test_spec_note_reset_history_and_concurrent_edits(api, spec_data):
    admin = spec_data.admin
    first, line = _spec_lines(api, spec_data)
    original = _spec_update(spec_data, line)
    note = api.client.post(SPECS, headers=admin, json=dict(original, option="note", note="  kiểm tra  ")).json()
    assert note["report"]["months"] == spec_data.report["months"]
    assert api.client.post(SPEC_SEARCH, headers=admin, json=spec_data.query).status_code == 409
    # A stale second line must roll back the otherwise valid first edit in the batch.
    batch = _spec_update(spec_data, first, line)
    assert api.client.post(SPECS, headers=api.headers["second"], json=batch).status_code == 409
    unchanged, pending = _spec_lines(api, spec_data, spec_revision=note["spec_revision"])
    assert pending["option"] == "note" and unchanged == first
    assert _spec_lines(api, spec_data, spec_revision=note["spec_revision"], state="noted") == [pending]
    saved = api.client.post(SPECS, headers=api.headers["second"], json=_spec_update(spec_data, pending)).json()
    done, = _spec_lines(api, spec_data, spec_revision=saved["spec_revision"], state="done")
    assert done["option"] == "bag25" and done["version"] > pending["version"]
    reset = api.client.post(SPECS, headers=admin, json=_spec_update(spec_data, done, option="reset")).json()
    assert reset["report"]["months"] == spec_data.report["months"]
    _, row = _spec_lines(api, spec_data, spec_revision=reset["spec_revision"])
    assert row["option"] == "" and len(row["history"]) == 3
    assert [event["by"] for event in row["history"]] == ["private-admin", "private-second", "private-admin"]
    assert row["history"][-1]["note"] == "kiểm tra"


def test_spec_updates_reject_forgery_mixed_sources_and_out_of_scope_selection(api, spec_data):
    first, _ = _spec_lines(api, spec_data)
    ore = _spec_lines(api, spec_data, source="Quặng")[0]
    february, = _spec_lines(api, spec_data, month=2)
    assert _spec_lines(api, spec_data, month=2, mode="issued") == []
    assert _spec_lines(api, spec_data, source="Gỗ viên nén") == []
    valid = _spec_update(spec_data, first)
    for body in (dict(valid, net=999, note="private-note"), dict(valid, option="note", note=" "),
                 dict(valid, selection=[dict(valid["selection"][0], vat=999)]), dict(valid, option="iron"),
                 _spec_update(spec_data, ore)):
        res = api.client.post(SPECS, headers=spec_data.admin, json=body)
        assert res.status_code == 422 and "private-note" not in res.text
    for body in (_spec_update(spec_data, first, ore), _spec_update(spec_data, first, first),
                 _spec_update(spec_data, february, month=1), _spec_update(spec_data, february, mode="issued"),
                 dict(valid, report_id=KEY), dict(valid, selection=[dict(key=KEY, version=0)])):
        assert api.client.post(SPECS, headers=spec_data.admin, json=body).status_code == 409
    assert _spec_lines(api, spec_data)[0] == first


def test_spec_revalidates_fingerprint_even_if_invoice_totals_do_not_change(api, spec_data, invoices):
    first, second = _spec_lines(api, spec_data)
    saved = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, first)).json()
    update = _spec_update(spec_data, second)
    for index in (-3, -2):
        invoices.rows[index] = invoices.rows[index]._replace(invoice_number="REN-21")
    conflict = api.client.post(SPECS, headers=spec_data.admin, json=update)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "GOODS_SPEC_CHANGED"
    fresh = spec_data.refresh()
    assert fresh["months"] == spec_data.report["months"] and fresh["report_id"] != update["report_id"]
    assert api.client.post(SPECS, headers=spec_data.admin, json=update).status_code == 409
    shown = api.client.get(REPORT, headers=spec_data.admin).json()
    assert shown["report"]["months"] == fresh["months"]
    row, _ = _spec_lines(api, spec_data, report_id=fresh["report_id"], spec_revision=saved["spec_revision"])
    assert row["changed"] and row["history"][0]["previous_source"] and not row["option"]


def test_spec_unissued_bulk_and_issued_bags_survive_unrelated_refresh(api, spec_data, invoices):
    first, second = _spec_lines(api, spec_data)
    feb, = _spec_lines(api, spec_data, month=2)
    for line, option in ((first, "bulk"), (second, "bag50"), (feb, "bulk")):
        saved = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, line, option=option))
        assert saved.status_code == 200
    invoices.rows[6] = invoices.rows[6]._replace(invoice_number="OTHER-123")
    updated = spec_data.refresh()
    assert updated["report_id"] != spec_data.query["report_id"]
    report = api.client.get(REPORT, headers=spec_data.admin).json()["report"]
    jan, feb = report["months"]
    for mode in ("posted", "issued"):
        parts = jan[mode]["goods_splits"]["KALY"]
        assert [(v["group"], v["net"], v["tonQty"]) for v in parts] == [
            ("Hàng rời", 100, 1.25), ("Hàng bao", 35, None),
        ]
    assert feb["posted"]["goods_splits"]["KALY"][0]["net"] == 100
    assert "goods_splits" not in feb["issued"]


@pytest.mark.parametrize(("original", "next_status"), [(1, 2), (2, 1)])
def test_legacy_spec_survives_payment_change_and_can_be_reset(api, spec_data, invoices, original, next_status):
    import json
    from backend import business_data

    # Simulate old reports with exact status fingerprints only.
    for i in (-3, -2):
        invoices.rows[i] = invoices.rows[i]._replace(invoice_status=original)
    old = spec_data.refresh()
    old.pop("report_id")
    for names in old["spec_index"].values():
        for block in names.values():
            block.pop("payment_keys", None)
    business_data.report_path().write_text(json.dumps(old), encoding="utf-8")
    spec_data.query["report_id"] = business_data.load_report()["report_id"]
    first, _ = _spec_lines(api, spec_data)
    saved = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, first)).json()
    for i in (-3, -2):
        invoices.rows[i] = invoices.rows[i]._replace(invoice_status=next_status)
    fresh = spec_data.refresh()
    spec_data.query.update(report_id=fresh["report_id"], spec_revision=saved["spec_revision"])
    shown = api.client.get(REPORT, headers=spec_data.admin)
    assert "payment_keys" not in shown.text
    for mode in ("posted", "issued"):
        current = shown.json()["report"]["months"][0][mode]
        assert current["goods_splits"] == saved["report"]["months"][0][mode]["goods_splits"]
        assert current["invoiceStatuses"] == fresh["months"][0][mode]["invoiceStatuses"]
    line, = _spec_lines(api, spec_data, state="done")
    assert not line["changed"] and not line["history"][0]["previous_source"]
    reset = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, line, option="reset"))
    assert reset.status_code == 200 and reset.json()["report"]["months"] == fresh["months"]


def test_payment_equivalence_does_not_cover_adjustments_cancellations_or_changed_values(api, spec_data, invoices):
    first, _ = _spec_lines(api, spec_data)
    saved = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, first)).json()
    base = invoices.rows[-3:-1]
    for status, changes in ((0, {}), (3, {}), (4, {}), (6, {}), (7, {}),
                            (2, {"invoice_number": "NEW-21"}), (2, {"qty": 5})):
        invoices.rows[-3:-1] = [r._replace(invoice_status=status, **changes) for r in base]
        fresh = spec_data.refresh()
        shown = api.client.get(REPORT, headers=spec_data.admin).json()
        assert shown["report"]["months"] == fresh["months"]
        row, _ = _spec_lines(api, spec_data, report_id=fresh["report_id"], spec_revision=saved["spec_revision"])
        assert row["changed"] and row["history"][0]["previous_source"] and not row["option"]


def test_spec_document_and_line_ordinal_stay_in_the_private_editor(api, spec_data, invoices, caplog):
    for i in (-3, -2):
        invoices.rows[i] = invoices.rows[i]._replace(spec_document=("789654", "QA/26"))
    first, second = _spec_lines(api, spec_data)
    assert invoices.calls[-1][2]["spec_details"] is True
    assert [(line["document_number"], line["document_serial"], line["ordinal"]) for line in (first, second)] == [
        ("789654", "QA/26", 1), ("789654", "QA/26", 2)]
    assert not ({"doc", "line", "account", "attachment_no", "header_description", "detail_description"} & set(first))
    february, = _spec_lines(api, spec_data, month=2)
    assert february["number"] is None and february["document_number"] is None and february["ordinal"] == 1
    saved = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, first))
    report = api.client.get(REPORT, headers=spec_data.admin)
    regular = api.client.post(INVOICES, headers=spec_data.admin, json={"report_id": spec_data.query["report_id"]})
    assert "spec_details" not in invoices.calls[-1][2]
    assert all(res.status_code == 200 for res in (saved, report, regular))
    for text in (saved.text, report.text, regular.text, caplog.text):
        assert "789654" not in text and "QA/26" not in text


def test_special_goods_require_explicit_choices_without_automatic_fertilizer_assignment(api, spec_data, invoices):
    for i, source in enumerate(("SULFATE", "Sodium Sulfate", "Dây Sling"), 6):
        invoices.rows[i] = invoices.rows[i]._replace(cargo_name=source)
    spec_data.query["report_id"] = spec_data.refresh()["report_id"]
    for name in ("Sodium Sulfate", "Dây Sling", "SULFATE"):
        line, = _spec_lines(api, spec_data, source=name)
        assert line["option"] == "" and not line["history"]
        if name != "SULFATE":
            bad = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, line, option="bulk"))
            assert bad.status_code == 422
        option = "bag50" if name == "SULFATE" else "other"
        saved = api.client.post(SPECS, headers=spec_data.admin, json=_spec_update(spec_data, line, option=option)).json()
        spec_data.query["spec_revision"] = saved["spec_revision"]
        split, = saved["report"]["months"][0]["issued"]["goods_splits"][name]
        assert split["type"] == ("Phân bón" if name == "SULFATE" else "Mặt hàng khác")


def _blank_query(data, **filters):
    return {**data.query, "queue": "missing", "source": "", **filters}


def _blank_page(api, data, **filters):
    response = api.client.post(SPEC_SEARCH, headers=data.admin, json=_blank_query(data, **filters))
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "private-out-of-scope" not in response.text
    return response.json()


def _confirmation(data, row, **changes):
    selection = [{k: row[k] for k in ("key", "version", "fingerprint")}]
    return dict(report_id=data.query["report_id"], month=1, view={"queue": "missing"}, selection=selection,
                option="coal", note="private-confirmation") | changes


def test_confirmation_access_and_private_fields(api, spec_data, invoices, monkeypatch, caplog):
    client, headers = api.client, api.headers
    monkeypatch.setenv("DASHBOARD_BUSINESS_READER_IDS", str(api.ids["viewer"]))
    query = _blank_query(spec_data)
    update = _confirmation(spec_data, dict(key=KEY, version=0, fingerprint=KEY))
    for route, body in ((SPEC_SEARCH, query), (SPECS, update)):
        assert client.post(route, json=body).status_code == 401
        for user in ("scoped", "local", "viewer", "manager"):
            assert client.post(route, headers=headers[user], json=body).status_code == 403
    assert not invoices.calls
    store = client.app.state.control_store
    with store._db(write=True) as db:
        staff = store._insert_user(db, "clerk", "Kinh doanh", "viewer", ["cua_lo", "ben_thuy"],
                                   "synthetic-account", business_spec_editor=True)
        db.execute("UPDATE users SET must_change_password=0 WHERE id=?", (staff["id"],))
        user = db.execute("SELECT * FROM users WHERE id=?", (staff["id"],)).fetchone()
        editor = {"Authorization": "Bearer " + store._session(db, user)["token"]}
    invoices.rows[0] = invoices.rows[0]._replace(spec_document=("123654", "TEST/PRV"))
    report = client.get(REPORT, headers=editor).json()
    assert report["can_edit_specs"] and report["confirmation_ready"] and not report["can_lookup_invoices"]
    target, = client.post(SPEC_SEARCH, headers=editor, json=dict(query, number="1")).json()["lines"]
    assert target["document_serial"] == "TEST/PRV"
    assert not set(target).intersection({"doc", "line", "customer", "account", "header_description", "review_evidence",
                                         "detail_description", "attachment_no", "matching_reference"})
    saved = client.post(SPECS, headers=editor, json=_confirmation(spec_data, target))
    assert saved.status_code == 200 and saved.headers["cache-control"] == "no-store"
    assert client.post(INVOICES, headers=editor, json=invoices.body).status_code == 403
    public = client.get(REPORT, headers=headers["viewer"])
    assert public.json()["report"] == saved.json()["report"]
    for field in ("private-confirmation", "spec_index", "fingerprint", target["key"],
                  target["fingerprint"], "123654", "TEST/PRV", "private-out-of-scope"):
        assert field not in public.text and field not in caplog.text


def test_confirmation_queue_totals_and_intersecting_filters(api, spec_data, monkeypatch):
    monkeypatch.setattr(business_api, "_PAGE_SIZE", 1)
    page = _blank_page(api, spec_data)
    assert (page["total"], page["pages"], page["net"], page["vat"]) == (2, 2, 200, 16)
    assert {"coal", "sand"} <= {v["code"] for v in page["options"][""]}
    unissued, = page["lines"]
    issued, = _blank_page(api, spec_data, page=2)["lines"]
    assert (unissued["review_group"], unissued["quantity"]) == ("values", None)
    assert issued["review_group"] == "unmatched" and issued["service_id"] == 900 and issued["vat"] == 8
    assert "suggestion" in issued and len(issued["fingerprint"]) == 64 and issued["source"] == ""
    assert _blank_page(api, spec_data, mode="issued")["lines"] == [issued]
    assert _blank_page(api, spec_data, review_group="values")["lines"] == [unissued]
    assert _blank_page(api, spec_data, service_ids=[900, 901], review_group="unmatched")["lines"] == [issued]
    assert _blank_page(api, spec_data, line_ref=issued["key"][:12].upper())["lines"] == [issued]
    for filters in (dict(month=2), dict(service_ids=[901]), dict(review_group="ambiguous"),
                    dict(mode="issued", review_group="values"), dict(line_ref=issued["key"][:12], number="99")):
        result = _blank_page(api, spec_data, **filters)
        assert result["total"] == result["net"] == result["vat"] == 0 and not result["lines"]
    for fields in (dict(line_ref="not-a-ref"), dict(line_ref="a"*13), dict(service_ids=[0]),
                   dict(service_ids=[True]), dict(service_ids=["900"]), dict(review_group="unknown")):
        invalid = api.client.post(SPEC_SEARCH, headers=spec_data.admin, json=_blank_query(spec_data, **fields))
        assert invalid.status_code == 422
    assert not any(line["source"] == "" for line in _spec_lines(api, spec_data, source=""))


def test_confirmation_partition_and_revision_include_only_the_selected_line(api, spec_data):
    from io import BytesIO
    from openpyxl import load_workbook

    admin, client = spec_data.admin, api.client
    pending, issued = _blank_page(api, spec_data)["lines"]
    old = spec_data.report
    change = _confirmation(spec_data, issued)
    saved = client.post(SPECS, headers=admin, json=change).json()
    assert saved["saved"] == 1 and saved["spec_revision"] != spec_data.query["spec_revision"]
    assert saved["result"]["spec_revision"] == saved["spec_revision"]
    assert saved["result"]["lines"] == [pending]
    assert (saved["result"]["net"], saved["result"]["vat"]) == (100, 8)
    classified = dict(group="Hàng rời", type="Than", net=100, vat=8, lines=1, tonQty=1.25)
    remainder = dict(group="Chưa xác định mặt hàng", type="Chưa xác định mặt hàng",
                     net=100, vat=8, lines=1, tonQty=None)
    for mode, parts in (("posted", [classified, remainder]), ("issued", [classified])):
        current = saved["report"]["months"][0][mode].copy()
        assert current.pop("goods_splits") == {"": parts}
        assert current == old["months"][0][mode]
    assert saved["report"]["months"][1:] == old["months"][1:]
    assert business_api.load_report() == old
    assert client.post(SPECS, headers=admin, json=change).status_code == 409
    assert client.post(SPEC_SEARCH, headers=admin, json=_blank_query(spec_data)).status_code == 409
    path = f"/api/business/export?report_id={old['report_id']}&month=1&spec_revision="
    assert client.get(path + spec_data.query["spec_revision"], headers=admin).status_code == 409
    exported = client.get(path + saved["spec_revision"], headers=admin)
    sheet = load_workbook(BytesIO(exported.content))["DT mặt hàng"]
    assert next(r for r in sheet.values if r[2] == "Trống tên trên Bravo") == (
        "Hàng rời", "Than", "Trống tên trên Bravo", 1, 100, 8, 108, 1.25)
    assert next(r[3:] for r in sheet.values if r[2] == "Chưa xác định mặt hàng") == (1, 100, 8, 108, None)
    # An unissued row with no weight can be identified without manufacturing a zero or an issued sale.
    final = client.post(SPECS, headers=admin, json=_confirmation(spec_data, pending, option="service")).json()
    assert final["result"]["total"] == final["result"]["net"] == final["result"]["vat"] == 0
    month = final["report"]["months"][0]
    assert month["issued"] == saved["report"]["months"][0]["issued"]
    assert month["posted"]["goods_splits"][""] == [
        classified, dict(group="Dịch vụ và thu nhập khác", type="Dịch vụ không gắn mặt hàng",
                         lines=1, net=100, vat=8, tonQty=None),
    ]


def test_confirmation_note_correction_and_reset_are_audited(api, spec_data):
    line, = _blank_page(api, spec_data, number="1")["lines"]
    for option, state in (("note", "noted"), ("coal", "done"), ("sand", "done"), ("reset", "pending")):
        body = _confirmation(spec_data, line, option=option, note=f"  Lý do {option}  ")
        assert api.client.post(SPECS, headers=spec_data.admin, json=dict(body, note="  ")).status_code == 422
        if option == "reset":
            # A note must not silently undo a confirmation.
            assert api.client.post(SPECS, headers=spec_data.admin, json=dict(body, option="note")).status_code == 409
        saved = api.client.post(SPECS, headers=spec_data.admin, json=body).json()
        spec_data.query["spec_revision"] = saved["spec_revision"]
        previous = line
        line, = _blank_page(api, spec_data, state=state, number="1")["lines"]
        assert line["version"] > previous["version"] and line["history"][0]["note"] == f"Lý do {option}"
        if option in ("note", "reset"):
            assert saved["report"]["months"] == spec_data.report["months"]
        else:
            part, = saved["report"]["months"][0]["issued"]["goods_splits"][""]
            assert part["type"] == ("Than" if option == "coal" else "Cát")
    assert line["option"] == "" and len(line["history"]) == 4


def test_confirmation_rejects_wrong_queue_batch_invalid_notes_and_injected_amounts(api, spec_data):
    admin, client = spec_data.admin, api.client
    pending, issued = _blank_page(api, spec_data)["lines"]
    named = _spec_lines(api, spec_data)[0]
    valid = _confirmation(spec_data, issued)
    entry, = valid["selection"]
    for filters in (dict(queue="missing", source="KALY"), dict(queue="spec", service_ids=[900]),
                    dict(queue="spec", review_group="unmatched")):
        assert client.post(SPEC_SEARCH, headers=admin, json=_blank_query(spec_data, **filters)).status_code == 422
    for change in (dict(note="  "), dict(note=""), dict(option="note", note="\t"),
                   dict(option="bag25"), dict(option="note", net=999), dict(selection=[dict(entry, vat=1)]),
                   dict(selection=[dict(entry, quantity=300)]), dict(selection=[dict(entry, group="Hàng khác")])):
        rejected = client.post(SPECS, headers=admin, json=valid | change)
        assert rejected.status_code == 422 and "private-confirmation" not in rejected.text
    for change in (dict(view={"queue": "spec"}), dict(view=None), dict(month=2),
                   dict(selection=[entry, *_confirmation(spec_data, pending)["selection"]]),
                   dict(selection=[entry, entry]), dict(selection=[dict(entry, key=named["key"])]),
                   dict(selection=[dict(entry, fingerprint=KEY)]), dict(selection=[dict(entry, version=1)]),
                   dict(selection=[dict(key=entry["key"], version=0)]), dict(report_id=KEY)):
        rejected = client.post(SPECS, headers=admin, json=valid | change)
        assert rejected.status_code == 409 and "private-confirmation" not in rejected.text
    assert client.post(SPECS, headers=admin, json=_confirmation(spec_data, pending, mode="issued")).status_code == 409
    assert _blank_page(api, spec_data)["lines"] == [pending, issued]
    assert _spec_lines(api, spec_data)[0] == named


def test_confirmation_zero_and_vat_only_are_for_notes_only(api, spec_data, invoices):
    for i, vat in ((6, 0), (7, -8)):
        invoices.rows[i] = invoices.rows[i]._replace(commodity=None, cargo_name="", cargo_issue="values",
                                                    amount=0, tax=vat, qty=0, gross=vat, subtotal=0, vat=vat)
    original = spec_data.refresh()
    spec_data.query["report_id"] = original["report_id"]
    for group, vat in (("zero", 0), ("vat_only", -8)):
        result = _blank_page(api, spec_data, review_group=group)
        assert (result["net"], result["vat"], result["total"]) == (0, vat, 1)
        target, = result["lines"]
        assert target["review_group"] == group
        body = _confirmation(spec_data, target)
        assert api.client.post(SPECS, headers=spec_data.admin, json=body).status_code == 422
        note = api.client.post(SPECS, headers=spec_data.admin, json=dict(body, option="note")).json()
        assert note["report"]["months"] == original["months"]
        spec_data.query["spec_revision"] = note["spec_revision"]
        noted, = _blank_page(api, spec_data, review_group=group, state="noted")["lines"]
        assert noted["option"] == "note"


@pytest.mark.parametrize("change", [dict(service=901), dict(review_evidence="private-changed-text")])
def test_confirmation_rechecks_source_without_relying_on_aggregate_amounts(api, spec_data, invoices, change):
    client, admin = api.client, spec_data.admin
    line, = _blank_page(api, spec_data, number="1")["lines"]
    body = _confirmation(spec_data, line)
    saved = client.post(SPECS, headers=admin, json=body).json()
    spec_data.query["spec_revision"] = saved["spec_revision"]
    done, = _blank_page(api, spec_data, state="done")["lines"]
    edit = _confirmation(spec_data, done, option="sand")
    invoices.rows[0] = invoices.rows[0]._replace(**change)
    assert client.post(SPECS, headers=admin, json=edit).status_code == 409
    fresh = spec_data.refresh()
    assert fresh["months"] == spec_data.report["months"]
    assert fresh["report_id"] != edit["report_id"]
    assert client.post(SPECS, headers=admin, json=edit).status_code == 409
    assert client.get(REPORT, headers=admin).json()["report"]["months"] == fresh["months"]
    spec_data.query["report_id"] = fresh["report_id"]
    changed, = _blank_page(api, spec_data, number="1")["lines"]
    assert changed["fingerprint"] != done["fingerprint"] and changed["changed"] and not changed["option"]
    assert "private-changed-text" not in str(changed)
    assert changed["history"][0]["previous_source"]
    assert client.post(SPECS, headers=admin, json=dict(edit, report_id=fresh["report_id"])).status_code == 409


def test_legacy_report_without_blank_membership_still_supports_named_specs(api, spec_data):
    import json
    from copy import deepcopy
    from backend import business_data

    line, = _blank_page(api, spec_data, number="1")["lines"]
    legacy = deepcopy(spec_data.report)
    legacy.pop("report_id")
    for names in legacy["spec_index"].values():
        names.pop("", None)
    business_data.report_path().write_text(json.dumps(legacy), encoding="utf-8")
    shown = api.client.get(REPORT, headers=spec_data.admin).json()
    assert shown["spec_ready"] and not shown["confirmation_ready"]
    spec_data.query["report_id"] = shown["report"]["report_id"]
    for route, body in ((SPEC_SEARCH, _blank_query(spec_data)), (SPECS, _confirmation(spec_data, line))):
        assert api.client.post(route, headers=spec_data.admin, json=body).status_code == 409
    named, _ = _spec_lines(api, spec_data, queue="spec")
    update = _spec_update(spec_data, named, option="bag25", view=dict(queue="spec"))
    saved = api.client.post(SPECS, headers=spec_data.admin, json=update)
    assert saved.status_code == 200
    assert set(saved.json()["report"]["months"][0]["posted"]["goods_splits"]) == {"KALY"}


def test_confirmation_secondary_filters_keep_signed_totals_and_hints_separate(api, spec_data, invoices, monkeypatch):
    from backend.bravo.invoices import line_key

    for i, reason in enumerate(("ambiguous", "status", "adjustment"), 6):
        amount, vat = (-40, -3) if reason == "adjustment" else (100, 8)
        invoices.rows[i] = invoices.rows[i]._replace(commodity=None, cargo_name="", cargo_issue=reason,
                                                    amount=amount, tax=vat, gross=amount + vat, subtotal=amount, vat=vat)
    report = spec_data.refresh()
    spec_data.query["report_id"] = report["report_id"]
    hint = {"code": "coal", "label": "Than", "reason": "Đối chiếu chứng từ"}
    monkeypatch.setattr(business_api.specs, "suggestions", lambda _: {line_key(invoices.rows[0]): hint})
    summary = _blank_page(api, spec_data)
    assert (summary["total"], summary["net"], summary["vat"]) == (5, 360, 29)
    for label, net, vat in (("ambiguous", 100, 8), ("other", 100, 8), ("adjustment", -40, -3)):
        group = _blank_page(api, spec_data, review_group=label)
        assert (group["total"], group["net"], group["vat"]) == (1, net, vat)
        assert group["lines"][0]["review_group"] == label
    suggested, = _blank_page(api, spec_data, review_group="suggested")["lines"]
    assert suggested["suggestion"] == hint and suggested["review_group"] == "unmatched"
    assert not suggested["option"] and suggested["version"] == 0
    assert api.client.get(REPORT, headers=spec_data.admin).json()["report"]["months"] == report["months"]
