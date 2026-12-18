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
