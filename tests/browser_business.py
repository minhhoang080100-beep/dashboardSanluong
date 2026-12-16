"""Test the built business view with real ASGI calls, isolated temporary accounts.

Run after building frontend. Pass a private aggregate file via --report.
The browser is offline and no service, TOS or Bravo connection is needed.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.main import app
from backend.control_store import ControlStore
from backend.business_data import load_report


def session(store, admin, name, role):
    user = store.create_user(admin, username=name, display_name=name, role=role,
                             terminals=["cua_lo", "ben_thuy"])
    return first_login(store, name, user)


def first_login(store, name, user):
    temporary = user["temporary_password"]
    token = store.login(name, temporary)["token"]
    return store.change_password(token, temporary, "Synthetic-password-2026!")


@contextmanager
def fixture(folder):
    store = ControlStore(folder / "control.sqlite3")
    first = first_login(store, "admin", store.bootstrap_admin())
    second = session(store, first["user"], "checker", "admin")
    viewer = session(store, first["user"], "businessuser", "viewer")
    os.environ["DASHBOARD_BUSINESS_READER_IDS"] = str(viewer["user"]["id"])
    app.state.control_store = store
    try:
        with TestClient(app) as client:
            yield client, first, second, viewer
    finally:
        del app.state.control_store


def test_views(client, first, second, viewer, channel, output):
    report = load_report()
    net = sum(m["posted"]["net"] for m in report["months"])
    dist = (ROOT / "frontend/dist").resolve()
    errors, unexpected = [], []

    def serve(route):
        request = route.request
        url = urlparse(request.url)
        if url.netloc == "dashboard.test":
            if url.path in ("/api/auth/me", "/api/business/report") or url.path.startswith("/api/business/adjustments"):
                res = client.request(request.method, url.path, content=request.post_data_buffer,
                                     headers={k: v for k, v in request.headers.items() if k in ("authorization","content-type")})
                return route.fulfill(status=res.status_code, json=res.json())
            if not url.path.startswith("/api/"):
                file = (dist / (url.path.lstrip("/") or "index.html")).resolve()
                if file.is_relative_to(dist) and file.is_file():
                    return route.fulfill(path=file)
        unexpected.append(url.path)
        route.abort()

    def snapshot(page, name):
        if output:
            output.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=str(output/(name+".png")))

    with sync_playwright() as tool:
        browser = tool.chromium.launch(channel=channel, headless=True)

        def visit(account, classic=False):
            page = browser.new_page(viewport={"width":1440,"height":960}, reduced_motion="reduce", service_workers="block")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", serve)
            page.set_default_timeout(6000)
            page.add_init_script("sessionStorage.setItem('port-dashboard-session', " + json.dumps(account["token"]) + ")")
            page.goto("https://dashboard.test/" + ("classic.html" if classic else "") + "#business")
            expect(page.locator(".biz-metric strong").first).to_have_text(f"{net:,}".replace(",", "."))
            return page

        page = visit(first)
        snapshot(page, "doanh-thu")
        expect(page.locator('.top-nav a[href="#business"]')).to_have_attribute("aria-current","page")
        page.locator(".biz-bars button").first.click()
        assert page.locator(".biz-head select").input_value() == "1"
        page.locator(".biz-bars button").first.click()
        page.get_by_role("button", name="Theo mặt hàng", exact=True).click()
        with page.expect_download() as event:
            page.get_by_role("button", name="Xuất CSV").click()
        assert str(net) in event.value.path().read_text(encoding="utf-8-sig")
        page.locator(".biz-switch select").select_option("issued")
        expected = sum(m["issued"]["net"] for m in report["months"])
        expect(page.locator(".biz-metric strong").first).to_have_text(f"{expected:,}".replace(",", "."))
        page.locator(".biz-switch select").select_option("posted")
        if report.get("provisional"):
            latest = report["provisional"][-1]
            page.locator(".biz-head select").select_option("1")
            page.get_by_role("button", name="Kỳ chưa có Excel", exact=True).click()
            expect(page.locator(".biz-head select")).to_have_value("")
            expect(page.locator(".biz-metric strong").first).to_have_text(
                f"{sum(m['posted']['net'] for m in report['provisional']):,}".replace(",", "."))
            snapshot(page, "bravo-tam-tinh")
            page.locator(".biz-head select").select_option(str(latest["month"]))
            for mode in ("issued", "posted"):
                page.locator(".biz-switch select").select_option(mode)
                expected = f"{latest[mode]['net']:,}".replace(",", ".")
                expect(page.locator(".biz-metric strong").first).to_have_text(expected)
            page.locator(".biz-switch").get_by_role("button", name="Sản lượng", exact=True).click()
            expect(page.locator(".biz-head select")).to_have_value("1")
            page.locator(".biz-head select").select_option("")
            page.get_by_role("button", name="Theo hóa đơn Bravo", exact=True).click()
            expect(page.locator(".biz-note").first).to_contain_text("Tấn dịch vụ")
            snapshot(page, "tan-hoa-don")
            with page.expect_download() as event:
                page.get_by_role("button", name="Xuất CSV").click()
            content = event.value.path().read_text(encoding="utf-8-sig")
            assert "Tấn dịch vụ" in content and "Thiếu mặt hàng" in content
        tabs = ["Sản lượng", "Đối chiếu", "Doanh thu", "Điều chỉnh"]
        if report.get("provisional"):
            tabs.insert(1, "Kỳ chưa có Excel")
        for tab in tabs:
            page.locator(".biz-switch").get_by_role("button", name=tab).click()
            if tab != "Điều chỉnh":
                for selector in page.locator(".biz-block .biz-choice button").all():
                    selector.click()
                    expect(page.locator(".biz-caption h2")).to_contain_text(selector.inner_text())
            for width in (320,390,768,1100,1440):
                page.set_viewport_size({"width":width,"height":900})
                page.wait_for_function("""() => {
                  const main = document.querySelector('main')
                  return main.scrollWidth <= main.clientWidth+1 && document.documentElement.scrollWidth <= innerWidth
                }""", timeout=3000)
                if width==390 and tab=="Doanh thu":
                    snapshot(page,"mobile")
        snapshot(page,"dieu-chinh")
        form = page.locator(".biz-adj-form")
        form.locator("select").first.select_option("1")
        form.locator("select").last.select_option("002")
        form.locator("input").first.fill("1.200")
        form.locator("input").last.fill("-30")
        form.locator("input").nth(2).fill("QA-only")
        form.locator("textarea").fill("Kiểm tra duyệt hai người")
        form.locator('button[type=submit]').click()
        page.locator('dialog button[type=submit]').click()
        expect(page.locator(".biz-adj-success")).to_be_visible()
        expect(page.get_by_role("button", name="Duyệt", exact=True)).to_have_count(0)
        other = visit(second, classic=True)
        other.locator(".biz-switch").get_by_role("button",name="Điều chỉnh").click()
        other.get_by_role("button",name="Duyệt",exact=True).click()
        other.locator("dialog button[type=submit]").click()
        expect(other.locator(".biz-adj-success")).to_be_visible()
        page.get_by_role("button", name="Tải lại",exact=True).click()
        expect(page.locator(".biz-metric strong").nth(2)).to_have_text(f"{net+1200:,}".replace(",", "."))
        reader = visit(viewer)
        expect(reader.locator(".biz-switch").get_by_role("button",name="Điều chỉnh")).to_have_count(0)
        expect(reader.locator(".biz-metric strong").nth(2)).to_have_text(f"{net+1200:,}".replace(",", "."))
        assert "QA-only" not in reader.locator("body").inner_text()
        browser.close()
    assert not errors, errors
    assert not unexpected, unexpected
    print("OK business report, CSV, scope, signed adjustment and separate review", report["year"], len(report["months"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--channel")
    args = parser.parse_args()
    os.environ["DASHBOARD_BRAVO_REFRESH_MINUTES"] = "0"
    os.environ["DASHBOARD_BUSINESS_FILE"] = str(args.report.resolve(strict=True))
    with TemporaryDirectory() as folder, fixture(Path(folder)) as accounts:
        test_views(*accounts, args.channel, args.output)
