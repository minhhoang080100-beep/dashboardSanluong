"""Check the default Soft UI dashboard against local Vite with intercepted data.

Run tests/browser_soft_preview.py --url http://127.0.0.1:5173
after starting the frontend with npm run dev.
"""
import argparse
import json
from urllib.parse import parse_qsl, urlparse

from playwright.sync_api import expect, sync_playwright

from browser_drilldown import operation_fixture
from browser_filter_support import apply_report, custom_period
from browser_navigation import active_view, go_view, install_navigation_fixture


DESTINATIONS = (
    ("overview", "Tổng quan"),
    ("production", "Khai thác"),
)


def check_navigation(page, *, business=False, admin=False):
    nav = page.get_by_role("navigation", name="Điều hướng chính", exact=True)
    links = nav.get_by_role("link")
    destinations = DESTINATIONS + ((("business", "Kinh doanh"),) if business else ())
    destinations += (("management", "Kế hoạch"),)
    if admin:
        destinations += (("admin", "Hệ thống"),)
    expect(links).to_have_count(len(destinations))
    for index, (view, label) in enumerate(destinations):
        expect(links.nth(index)).to_have_attribute("href", f"#{view}")
        expect(links.nth(index)).to_have_accessible_name(label)
    expect(page.locator(".report-shortcuts")).to_have_count(0)
    return nav


def check_period_picker(page):
    period = page.get_by_label("Loại kỳ", exact=True)
    if not page.evaluate("CSS.supports('appearance: base-select') && CSS.supports('selector(::picker(select))')"):
        return  # The platform picker is not exposed in the DOM.
    expect(period).to_have_css("appearance", "base-select")
    period.press("Space")
    expect(period.locator("option:checked")).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(period.locator('option[value="year"]')).to_be_focused()
    page.keyboard.press("Escape")
    expect(period).to_be_focused()
    expect(period).to_have_value("custom")
    expect(page.locator("#end-date")).to_have_value("2026-01-08")
    period.press("Space")
    page.keyboard.press("Home")
    page.keyboard.press("Enter")
    expect(period).to_have_value("day")
    expect(page.locator("#report-day")).to_be_visible()


def visit_account_view(page, view):
    account = page.locator(".sidebar-account")
    account.locator("summary").click()
    link = account.locator(f'a[href="#{view}"]')
    link.click()
    expect(account).not_to_have_attribute("open", "")
    expect(link).to_have_attribute("aria-current", "page")
    expect(account.locator('[aria-current="page"]')).to_have_count(1)
    active_view(page, "admin")
    if view == "admin":
        expect(page.get_by_role("heading", name="Tài khoản nội bộ", exact=True)).to_be_visible()
    else:
        expect(page.get_by_role("heading", name="Đăng nhập API", exact=True)).to_be_visible()


def check_scoped_account(page, url, role, terminals):
    state, auth = install_navigation_fixture(page, role, terminals=terminals)
    page.goto(f"{url}#api-inspector")
    active_view(page, "overview")
    expect(page.locator(".executive-home")).to_be_visible()
    check_navigation(page, admin=role == "admin")
    account = page.locator(".sidebar-account")
    account.locator("summary").click()
    expect(account.get_by_role("link", name="Giao diện cũ")).to_have_attribute("href", "/classic.html")
    expect(account.locator('a[href="#api-inspector"]')).to_have_count(0)
    expect(account.locator('a[href="#admin"]')).to_have_count(1 if role == "admin" else 0)
    page.keyboard.press("Escape")
    if role == "admin":
        visit_account_view(page, "admin")
    else:
        page.evaluate("location.hash = 'admin'")
        page.wait_for_function("location.hash === '#overview'")
        active_view(page, "overview")
        expect(page.locator("#admin-content")).to_have_count(0)
        assert not any(path.startswith(("/users", "/admin/")) for path in state["requests"])
    go_view(page, "management")
    expect(page.get_by_role("heading", name="Danh sách kế hoạch", exact=True)).to_be_visible()
    go_view(page, "production")
    page.locator('.operation-switch a[href="#voyages"]').click()
    active_view(page, "production")
    expect(page.locator("#voyages")).to_be_in_viewport()
    assert not any(path.startswith(("/admin/corporate-api/", "/business/")) for path in state["requests"])
    assert not auth["unexpected"], auth["unexpected"]


def check_layout(page, navigation, width, height, *, bottom=False):
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("""async () => {
        window.scrollTo(0, 0);
        await document.fonts.ready;
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")
    # Responsive charts and tables resize in their ResizeObserver callbacks.
    page.wait_for_function("document.documentElement.scrollWidth <= innerWidth", timeout=2000)
    page.wait_for_function("""() => {
        const main = document.getElementById('main-content');
        return main.scrollWidth <= main.clientWidth && main.clientHeight > 0;
    }""", timeout=2000)
    rail = page.get_by_role("banner")
    expect(rail).to_have_css("position", "fixed")
    box = rail.bounding_box()
    assert 0 <= box["x"] and box["x"] + box["width"] <= width, box
    assert 0 <= box["y"] and box["y"] + box["height"] <= height, box
    if bottom:
        expect(navigation).to_have_css("flex-direction", "row")
        assert box["height"] <= 60, box
        for link in navigation.get_by_role("link").all():
            expect(link.locator("svg")).to_be_visible()
            expect(link.locator(".sidebar-nav-text")).to_have_css("clip-path", "inset(50%)")
            expect(link.locator(".sidebar-nav-short")).to_have_count(0)
        assert box["y"] + box["height"] >= height - 32, box
    else:
        expect(navigation).to_have_css("flex-direction", "column")
        assert box["width"] <= 80 and box["x"] + box["width"] <= page.get_by_role("main").bounding_box()["x"], box
    marker = page.locator(".soft-dock-indicator").bounding_box()
    current = navigation.locator('[aria-current="page"]').bounding_box()
    for axis, extent in [('x', 'width'), ('y', 'height')]:
        assert abs(marker[axis] + marker[extent] / 2 - current[axis] - current[extent] / 2) <= 1
    for link in navigation.get_by_role("link").all():
        expect(link).to_be_in_viewport(ratio=1)
        target = link.bounding_box()
        assert min(target["width"], target["height"]) >= 44, target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:5173")
    origin = urlparse(parser.parse_args().url)
    if origin.scheme not in {"http", "https"} or origin.hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Use a local preview server.")
    errors = []

    def static_only(route):
        # API fixtures handle requests first. Only local page assets may reach Vite.
        request = route.request
        target = urlparse(request.url)
        if (target.scheme, target.netloc) == (origin.scheme, origin.netloc) and request.method == "GET" and not target.path.startswith("/api/"):
            route.continue_()
        else:
            errors.append(f"Unexpected request {request.method} {target.path}")
            route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        url = f"{origin.scheme}://{origin.netloc}{origin.path or '/'}"

        def new_page():
            tab = browser.new_page(viewport={"width": 1440, "height": 1000},
                                   reduced_motion="reduce", service_workers="block")
            tab.set_default_timeout(10000)
            tab.on("pageerror", lambda error: errors.append(str(error)))
            tab.route("**/*", static_only)
            return tab

        for role, terminals in (("viewer", ["cua_lo"]), ("manager", ["cua_lo", "ben_thuy"]),
                                ("admin", ["ben_thuy"])):
            scoped = new_page()
            check_scoped_account(scoped, url, role, terminals)
            scoped.close()

        page = new_page()
        state, auth = install_navigation_fixture(page)
        inspected = []
        cargo_requests = []

        def inspect_day(route):
            url = urlparse(route.request.url)
            report = next(r for r in state["reports"] if r["report_id"] == url.path.split("/")[-2])
            selection = dict(parse_qsl(url.query))
            if "cargo" in selection:
                cargo_requests.append(selection["cargo"])
            else:
                inspected.append(selection["day"])
            route.fulfill(json=operation_fixture({"meta": {**report, "source_read_at": "2026-02-01T10:00:00+07:00"}}, selection))

        page.route("**/api/reports/*/operations?*", inspect_day)
        # A Bravo outage must leave SmartTOS navigation and metrics usable.
        page.route("**/api/business/report", lambda r: r.fulfill(status=503, json={"detail":"Chưa có báo cáo Bravo"}))
        page.goto(url)
        nav = check_navigation(page, business=True, admin=True)
        overview = nav.get_by_role("link", name="Tổng quan", exact=True)
        production = nav.get_by_role("link", name="Khai thác", exact=True)
        plans = nav.get_by_role("link", name="Kế hoạch", exact=True)
        cards = page.get_by_role("region", name="Chỉ tiêu tổng quan").get_by_role("article")
        expect(cards).to_have_count(3)
        expect(page.get_by_role("banner").locator("img")).to_have_count(0)
        active_view(page, "overview")

        # Use actual keyboard navigation to exercise :focus-visible.
        page.get_by_role("link", name="Đến nội dung chính").focus()
        page.keyboard.press("Tab")
        expect(overview).to_be_focused()
        expect(overview.locator(".sidebar-nav-text")).to_have_css("opacity", "1")
        page.keyboard.press("Escape")
        expect(overview).to_be_focused()
        expect(overview.locator(".sidebar-nav-text")).to_have_css("opacity", "0")
        page.keyboard.press("Tab")
        expect(production).to_be_focused()
        expect(production.locator(".sidebar-nav-text")).to_have_css("opacity", "1")

        for width, height in [(1440, 1000), (1280, 720), (1024, 900), (1200, 500), (768, 900), (844, 421)]:
            check_layout(page, nav, width, height)
            if width >= 1121 and height >= 720:
                expect(page.locator(".panel-update button")).to_be_in_viewport(ratio=1)
        count = len(state["reports"])
        go_view(page, "production")
        for view in ("production", "cargo", "voyages", "customers"):
            link = page.locator(f'.operation-switch a[href="#{view}"]')
            link.click()
            active_view(page, "production")
            expect(link).to_have_attribute("aria-current", "page")
            expect(page.locator(f"#{view}")).to_be_visible()
            expect(page.locator(".operation-switch [aria-current]")).to_have_count(1)
            check_layout(page, nav, 844, 421)
        assert len(state["reports"]) == count
        go_view(page, "overview")
        page.set_viewport_size({"width": 1366, "height": 900})
        search = page.get_by_role("combobox", name="Tìm trong báo cáo")
        page.keyboard.press("Control+k")
        expect(search).to_be_focused()
        search.fill("hang kiem thu")
        page.keyboard.press("Enter")
        expect(page.locator("dialog[open]")).to_be_visible()
        page.wait_for_function("document.querySelector('dialog tbody tr') !== null")
        assert set(cargo_requests) == {"Hàng kiểm thử"}, cargo_requests
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(0)
        page.locator(".exec-progress .exec-link").click()
        active_view(page, "management")
        expect(page.locator("#management-tab-progress")).to_have_attribute("aria-selected", "true")
        expect(page.locator(".throughput-progress")).to_be_visible()
        overview.click()
        expect(cards).to_have_count(3)
        search.fill("khach hang")
        page.keyboard.press("Enter")
        expect(page.locator("#customers")).to_be_in_viewport()
        active_view(page, "production")
        overview.click()
        expect(page.locator("#dashboard-title")).to_be_in_viewport()
        search.fill("nguon du lieu")
        page.keyboard.press("Enter")
        expect(page.locator("#data-quality")).to_have_attribute("open", "")
        active_view(page, "production")
        overview.click()
        expect(page.locator("#dashboard-title")).to_be_in_viewport()
        toggle = page.get_by_role("button", name="Bộ lọc", exact=True)
        export = page.get_by_role("button", name="Xuất báo cáo CSV")
        quick = page.get_by_role("group", name="Xem nhanh theo kỳ", exact=True)
        today = quick.get_by_role("button", name="Hôm nay", exact=True)
        for label in ("Hôm nay", "Tuần này", "Tháng này", "Từ đầu năm"):
            expect(quick.get_by_role("button", name=label, exact=True)).to_be_visible()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        previous = len(state["reports"])
        toggle.click()
        custom_period(page, "2026-01-01", "2026-01-08")
        expect(export).to_be_disabled()
        expect(today).to_be_disabled()
        check_period_picker(page)
        page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        expect(export).to_be_enabled()
        expect(today).to_be_enabled()
        assert len(state["reports"]) == previous
        toggle.click()
        custom_period(page, "2026-01-01", "2026-01-08")
        apply_report(page)
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(page.locator(".applied-period")).to_contain_text("01/01/2026 – 08/01/2026")
        expect(page.locator(".recharts-area-curve")).to_be_visible()
        page.get_by_role("button", name="Biểu đồ cột", exact=True).click()
        expect(page.locator(".recharts-bar-rectangle").first).to_be_visible()
        page.get_by_role("button", name="Biểu đồ đường", exact=True).click()
        expect(page.locator(".recharts-area-curve")).to_be_visible()
        point = page.locator(".recharts-area-dot").first
        point.scroll_into_view_if_needed()
        box = point.bounding_box()
        page.mouse.click(box["x"] + box["width"]/2, box["y"] + box["height"]/2)
        dialog = page.get_by_role("dialog", name="Chi tiết sản lượng")
        expect(dialog).to_contain_text("Sản lượng ngày 01/01/2026")
        expect(dialog.locator(".voyage-pagination")).to_be_visible()
        assert inspected[-1] == "2026-01-01"
        operation_filter = dialog.locator(".explorer-tools select")
        if operation_filter.evaluate("s => getComputedStyle(s).appearance === 'base-select'"):
            operation_filter.click()
            expect(operation_filter.locator("option:checked")).to_be_focused()
            page.keyboard.press("Escape")
            expect(operation_filter).to_be_focused()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        page.get_by_role("button", name="Theo tháng", exact=True).click()
        expect(page.locator(".recharts-bar-rectangle").first).to_be_visible()
        expect(page.get_by_role("group", name="Loại biểu đồ")).to_have_count(0)
        page.set_viewport_size({"width": 320, "height": 800})
        toggle.click()
        period = page.get_by_label("Loại kỳ", exact=True)
        if period.evaluate("s => getComputedStyle(s).appearance === 'base-select'"):
            period.click()
            choice = period.locator('option[value="week"]')
            expect(choice).to_be_in_viewport(ratio=1)
            assert choice.bounding_box()["height"] >= 44
            choice.click()
            expect(page.locator("#report-week")).to_be_visible()
        custom_period(page, "2026-01-01", "2026-01-31")
        apply_report(page)
        expect(page.locator("#dashboard-title")).to_be_in_viewport()
        targets = page.locator('.history-chart rect[cursor="pointer"]')
        expect(targets).to_have_count(31)
        targets.nth(15).click()
        expect(dialog).to_contain_text("Sản lượng ngày 16/01/2026")
        expect(dialog.locator(".voyage-pagination")).to_be_visible()
        assert inspected[-1] == "2026-01-16"
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        menu = page.get_by_role("button", name="Danh mục báo cáo")
        menu.click()
        source = page.locator(".report-menu").get_by_role("link", name="Nguồn dữ liệu", exact=True)
        expect(source).to_have_attribute("href", "#data-quality")
        source.click()
        expect(page.locator("#data-quality")).to_have_attribute("open", "")
        expect(page.locator("#data-quality")).to_be_in_viewport()
        expect(menu).to_have_attribute("aria-expanded", "false")
        active_view(page, "production")
        overview.click()
        menu.click()
        with page.expect_response(lambda r: urlparse(r.url).path == "/api/dashboard"):
            today.click()
        expect(cards).to_have_count(3)
        dates = state["reports"][-1]["filters"]
        assert dates["start_date"] == dates["end_date"] == page.evaluate(
            "new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Ho_Chi_Minh' })")
        expect(menu).to_have_attribute("aria-expanded", "false")
        menu.click()
        scope = page.get_by_role("tab", name="Cầu 5", exact=True)
        scope.click()
        expect(scope).to_have_attribute("aria-selected", "true")
        expect(cards).to_have_count(3)
        assert state["reports"][-1]["filters"]["production_scope"] == "vietsun"
        page.keyboard.press("Escape")
        expect(menu).to_be_focused()
        expect(scope).to_be_hidden()
        count = len(state["reports"])

        for width, height in [(844, 390), (320, 800), (390, 844)]:
            check_layout(page, nav, width, height, bottom=True)
            plans.click()
            active_view(page, "management")
            expect(page.get_by_role("heading", name="Danh sách kế hoạch", exact=True)).to_be_visible()
            check_layout(page, nav, width, height, bottom=True)
            page.go_back()
            active_view(page, "overview")
            menu.click()
            expect(scope).to_have_attribute("aria-selected", "true")
            menu.click()
            expect(cards).to_have_count(3)
        assert len(state["reports"]) == count, "Returning to the report should retain its snapshot."

        visit_account_view(page, "admin")
        visit_account_view(page, "api-inspector")
        expect(page.locator(".api-inspector-resource")).to_have_count(1)
        assert "/admin/corporate-api/inspect" not in state["requests"]
        go_view(page, "overview")
        expect(cards).to_have_count(3)
        account = page.locator(".sidebar-account > summary")
        account.click()
        change = page.get_by_role("button", name="Đổi mật khẩu", exact=True)
        expect(change).to_be_in_viewport(ratio=1)
        page.keyboard.press("Escape")
        expect(change).to_be_hidden()
        expect(account).to_be_focused()
        account.click()
        change.click()
        expect(page.get_by_label("Mật khẩu hiện tại", exact=True)).to_be_visible()
        page.get_by_role("button", name="Quay lại báo cáo").click()
        account.click()
        page.get_by_role("button", name="Đăng xuất", exact=True).click()
        expect(page.get_by_role("textbox", name="Tài khoản", exact=True)).to_be_visible()
        assert not errors and not auth["unexpected"], (errors, auth["unexpected"])
        browser.close()
    print(json.dumps({"status": "passed", "data": "synthetic", "viewports": 9,
                      "checks": ["compact navigation", "keyboard labels", "report tabs", "cargo lookup", "plan progress", "search", "menu",
                                 "quick periods", "filters", "select pickers", "chart types", "day detail", "scope",
                                 "planning/back", "account", "role and terminal access"]}))


if __name__ == "__main__":
    main()
