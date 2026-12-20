"""Offline overview regression. Build frontend/dist, then run python tests/browser_quality_overview.py."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from browser_navigation import install_navigation_fixture
from browser_smoke import fixture
from test_business_refresh import line
from backend.business_data import report_digest
from backend.business_goods import goods_catalog
from backend.business_refresh import _aggregate_sales
from backend.report_quality import receipt_review


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SHOTS = ROOT / ".pytest_cache" / "dashboard-overview"
ORIGIN = "https://dashboard.test"
FILTERS = dict(start_date="2026-04-01", end_date="2026-06-30", terminal="all", production_scope="nghe_tinh")


def operations(filters):
    assert filters == FILTERS
    report = fixture(filters, cua_lo_tonnage=0)
    report["overview"].update(tonnage_status="partial", trend_tonnage=None)
    report["meta"]["generated_at"] = "2026-07-31T08:00:00+07:00"
    base = dict(operation_day=date(2026, 4, 1), vessel_id="101", unit_code="TAN", mass_unit_known=True,
                quantity=1, quantity_unit="Kiện", cargo_name="Hàng kiểm thử", customer_id=1)
    # DWT is the default reason when both are present. The shortcut must override it.
    report["meta"]["review"] = receipt_review([
        dict(base, id=1, operation_code="TEST-ZERO", terminal_id="cua_lo", terminal_name="Cửa Lò",
             native_weight=0, tonnage=0, zero_weight_positive_count=1),
        dict(base, id=2, operation_code="TEST-DWT", terminal_id="ben_thuy", terminal_name="Bến Thủy",
             native_weight=2000, tonnage=2000, vessel_dwt=1500, over_dwt_count=1),
    ])
    return report


def revenue():
    # Include other quarters so a silent fallback to year-to-date changes the counts and amount.
    rows = [line(m, doc=m, booked=date(2026, m, 1), cargo_name="Đá rời", amount=m * 100,
                 subtotal=m * 100, tax=m * 8, vat=m * 8, gross=m * 108) for m in range(1, 8)]
    rows.append(line(8, doc=8, booked=date(2026, 5, 2), commodity=10, cargo_name="Thép cuộn"))
    report = _aggregate_sales(rows, 2026, 1, 7, "08:00 ngày 31/07/2026")
    report["report_id"] = report_digest(report)
    return dict(report=report, goods_catalog=goods_catalog(report), adjustments=[], can_manage=False)


def static_asset(route):
    target = urlparse(route.request.url)
    asset = (DIST / (target.path.lstrip("/") or "index.html")).resolve()
    if (target.scheme, target.netloc) == ("https", "dashboard.test") and asset.is_relative_to(DIST) and asset.is_file():
        route.fulfill(path=asset)
    else:
        route.abort()


def capture(page, name):
    page.evaluate("document.fonts.ready")
    page.screenshot(path=SHOTS / f"{name}.png", animations="disabled")
    overflowing = page.evaluate("""() => [...document.querySelectorAll(
        'html, body, main, .executive-home, .exec-attention, .receipt-review, .biz-root'
    )].filter(e => e.clientWidth && e.scrollWidth > e.clientWidth + 1)
      .map(e => [e.className || e.tagName, e.clientWidth, e.scrollWidth])""")
    assert not overflowing, (name, overflowing)


def check(browser, name, width, height):
    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                  service_workers="block", offline=True)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.clock.set_fixed_time(datetime(2026, 7, 31, 1, tzinfo=timezone.utc))
    page.route("**/*", static_asset)
    state, auth = install_navigation_fixture(page, role="viewer")
    auth["user"]["business_reader"] = True
    snapshot = revenue()
    snapshot.update(active_year=2026, available_years=[2026, 2025], can_read_history=True)
    page.route("**/api/business/report", lambda route: route.fulfill(json=snapshot))
    past = revenue()
    past.update(active_year=2026, available_years=[2026, 2025], historical=True, can_read_history=True,
                archive_incomplete=True)
    past["report"].update(year=2025, asOf="12:00 ngày 01/08/2025")
    page.route("**/api/business/report?year=2025", lambda route: route.fulfill(json=past))
    page.route("**/api/business/report?year=2024", lambda route: route.fulfill(
        status=404, json={"detail": "Chưa có dữ liệu Bravo năm 2024."}))
    page.add_init_script(f"localStorage.setItem('port-report-filters-9001', JSON.stringify({json.dumps(FILTERS)}))")
    page.goto(ORIGIN + "/#overview")

    alerts = page.get_by_role("region", name="Cần kiểm tra")
    expect(alerts.get_by_role("link", name="SmartTOS · 2 phiếu cần đối chiếu")).to_be_visible()
    expect(alerts.get_by_role("link", name="1 vượt DWT khai báo")).to_be_visible()
    zero = alerts.get_by_role("link", name="1 ghi 0 tấn")
    pending = alerts.locator("button", has_text="3 dòng chờ xác nhận quy cách")
    expect(pending).to_contain_text("1.500 đ trước VAT")
    expect(page.locator(".exec-money-value")).to_contain_text("1.600")
    expect(page.locator(".exec-metrics .kpi-primary .kpi-caution")).to_have_text("Số tấn tạm tính")
    expect(page.locator(".exec-bars button")).to_have_count(3)
    alerts.evaluate("e => e.scrollIntoView({block:'center'})")
    capture(page, name + "-overview")

    zero.click()
    expect(page).to_have_url(ORIGIN + "/#data-quality")
    details = page.locator("#receipt-details")
    expect(details).to_be_visible()
    expect(details.locator("select")).to_have_value("zero_weight")
    expect(details.locator("tbody tr")).to_have_count(1)
    expect(details).to_contain_text("TEST-ZERO")
    expect(details).to_contain_text("Đối chiếu khối lượng với chứng từ gốc.")
    expect(details).not_to_contain_text("TEST-DWT")
    details.locator("tbody tr").evaluate("e => e.scrollIntoView({block:'center'})")
    capture(page, name + "-receipt")

    page.go_back()
    expect(page).to_have_url(ORIGIN + "/#overview")
    pending.click()
    expect(page).to_have_url(ORIGIN + "/#business")
    expect(page.locator('.biz-root select[aria-label="Kỳ báo cáo"]')).to_have_value("Q2")
    heading = page.locator(".biz-caption h2")
    expect(heading).to_contain_text("Theo loại hàng · Chờ xác nhận · Quý 2")
    expect(page.locator(".biz-root table")).to_contain_text("Đá rời")
    expect(page.locator(".biz-root table")).not_to_contain_text("Thép cuộn")
    heading.evaluate("e => e.scrollIntoView({block:'center'})")
    capture(page, name + "-goods")
    year = page.get_by_label("Năm kinh doanh")
    year.select_option("older")
    expect(page.get_by_label("Nhập năm kinh doanh")).to_be_visible()
    capture(page, name + "-year")
    page.locator(".biz-year-input").get_by_role("button", name="Hủy").click()
    expect(year).to_have_value("2026")
    year.select_option("2025")
    expect(page.locator(".biz-warning")).to_contain_text("Chưa xác nhận đủ dữ liệu đến hết năm")
    expect(year).to_have_value("2025")
    expect(page.locator(".spec-entry")).to_have_count(0)
    expect(page.locator(".biz-switch")).not_to_contain_text("Điều chỉnh")
    page.get_by_label("Kỳ báo cáo", exact=True).select_option("Q2")
    expect(page.locator(".biz-metric strong").first).to_have_text("1.600")
    capture(page, name + "-archive")
    year.select_option("2024")
    expect(page.get_by_role("alert")).to_contain_text("Chưa có dữ liệu Bravo năm 2024")
    expect(page.locator(".biz-metric")).to_have_count(0)
    page.get_by_role("button", name="Về báo cáo hiện hành").click()
    expect(year).to_have_value("2026")
    expect(page.locator(".biz-warning")).to_have_count(0)
    assert state["reports"] and not auth["unexpected"] and not errors, (auth["unexpected"], errors)
    context.close()


if __name__ == "__main__":
    assert (DIST / "index.html").is_file(), "Build frontend/dist first"
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw, patch("browser_navigation.fixture", operations):
        chrome = pw.chromium.launch(channel="chrome", headless=True)
        for viewport in [("desktop", 1440, 1000), ("mobile", 360, 800)]:
            check(chrome, *viewport)
            print(f"Passed {viewport[0]} overview, zero-weight receipt, Q2 goods, archived and unavailable years")
        chrome.close()
