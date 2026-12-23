"""Exercise built plan alerts in offline Chrome. All responses and account data are synthetic."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from browser_navigation import install_navigation_fixture

DIST = (Path(__file__).resolve().parents[1] / "frontend" / "dist").resolve()
STAMP = "2026-12-21T00:00:00Z"


def fixture(role):
    can_reply = role in ("admin", "operations")
    item = dict(id=1, version=1, terminal="cua_lo", period_type="month", period_key="2026-12",
                as_of="2026-12-20", milestone_date="2026-12-20", kind="production",
                level=2, reason="Chưa đạt mốc lũy kế.", expected=180000, actual=162000,
                target=280000, cumulative=162000, remaining=118000, days_left=11,
                daily_required=118000 / 11, percent=90, gap=18000, failures=2, status="open",
                escalation=3, escalation_reason="Quá hạn lập phương án. Báo Ban lãnh đạo.",
                response_due=None, unread=role != "none", can_respond=can_reply,
                history=[dict(action="opened", at=STAMP, by=None, message="Mở cảnh báo cấp 2.")])
    items = [item]
    if role == "admin":
        items.append(dict(item, id=2, terminal="ben_thuy", kind="data", level=0, escalation=0,
                          escalation_reason=None, reason="Cần đối soát các phiếu thiếu khối lượng.",
                          milestone_date=None, expected=None, actual=None, percent=None, gap=None,
                          history=[], unread=False))
        items.append(dict(item, id=3, status="resolved", period_key="2026-11", can_respond=False,
                          unread=False, history=[dict(action="replaced", at=STAMP, by=None,
                                                      message="Đã thay đổi phiên bản kế hoạch.")]))
    return dict(items=items, unread=int(item["unread"]), checked_at=STAMP, as_of=item["as_of"],
                checking=False, failed=False, can_configure=role == "admin",
                settings=dict(revision=1, warning=95, critical=85, response_hours=24))


def visit(browser, role, errors, classic=False):
    page = browser.new_page(viewport={"width": 1440, "height": 960}, service_workers="block",
                            reduced_motion="reduce", locale="vi-VN", timezone_id="Asia/Ho_Chi_Minh")
    page.set_default_timeout(7000)
    page.on("pageerror", lambda err: errors.append(str(err)))

    def assets(route):
        url = urlparse(route.request.url)
        path = (DIST / (url.path.lstrip("/") or "index.html")).resolve()
        if url.netloc == "dashboard.test" and path.is_relative_to(DIST) and path.is_file():
            return route.fulfill(path=path)
        errors.append(url.path)
        route.abort()

    page.route("**/*", assets)
    _, auth = install_navigation_fixture(page, "admin" if role == "admin" else "viewer",
                                         terminals=["cua_lo"] if role in ("operations", "none") else None)
    auth["user"]["alert_role"] = "none" if role == "admin" else role
    snapshot = fixture(role)
    actions = []

    def intercept(route):
        req = route.request
        url = urlparse(req.url)
        assert url.netloc == "dashboard.test" and not url.query
        assert req.headers.get("authorization") == "Bearer synthetic-browser-token"
        if url.path == "/api/plan-alerts":
            assert req.method == "GET"
        else:
            action = url.path.split("/")[-1]
            assert req.method == "POST" and role != "none"
            actions.append(action)
            if action == "check":
                assert role == "admin"
            else:
                payload = req.post_data_json
                if action == "settings":
                    assert role == "admin" and payload == dict(revision=1, warning=96, critical=86, response_hours=12)
                    snapshot["settings"] = dict(payload, revision=2)
                else:
                    row = next(item for item in snapshot["items"] if item["id"] == payload["id"])
                    assert payload["version"] == row["version"]
                    if action == "read":
                        assert row["unread"]
                        snapshot["unread"] -= 1
                        row["unread"] = False
                    else:
                        assert row["can_respond"] and action in ("acknowledge", "plan")
                        row["version"] += 1
                        row["status"] = "planned" if action == "plan" else "acknowledged"
                        event = dict(action=action, at=STAMP, by="Phòng Khai thác", message="Đã tiếp nhận.")
                        if action == "plan":
                            assert payload["cause"] == "Tàu chậm" and payload["remedy"] == "Bổ sung ca"
                            assert payload.get("expected_tons") == (200.5 if row["kind"] == "production" else None)
                            assert payload["due_date"] == deadline()
                            event.update(payload, message="Cập nhật phương án.")
                        row["history"].insert(0, event)
        route.fulfill(json=snapshot)

    page.route("**/api/business/report*", lambda route: route.fulfill(status=503, json={"detail": "Offline"}))
    page.route("**/api/plan-alerts**", intercept)
    page.goto("https://dashboard.test/" + ("classic.html" if classic else "") + "#overview")
    expect(page.locator(".plan-alert-bell")).to_be_visible()
    return page, snapshot, actions, auth["unexpected"]


def deadline():
    return (datetime.now(timezone(timedelta(hours=7))) + timedelta(days=7)).date().isoformat()


def no_overflow(page, width, selector):
    page.set_viewport_size({"width": width, "height": 850})
    root = page.locator(selector)
    expect(root).to_be_visible()
    # Recharts and the navigation layout measure on successive resize frames.
    page.wait_for_function("""width => innerWidth === width &&
      document.querySelector('.main-content').clientWidth > 0 &&
      document.querySelector('.plan-alert-bell').getBoundingClientRect().left >= 0""", arg=width)
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert root.evaluate("""el => el.scrollWidth <= el.clientWidth+1 &&
      document.documentElement.scrollWidth <= innerWidth+1 &&
      el.getBoundingClientRect().right <= innerWidth+1"""), (width, selector)
    assert page.locator(".plan-alert-bell").evaluate("""el => {
      const a=el.getBoundingClientRect();
      return [...document.querySelectorAll('.sidebar-account,.workspace-toggle,.workspace-heading,.report-search')].every(other=>{
        const b=other.getBoundingClientRect();
        return !b.width || a.left>=b.right || a.right<=b.left || a.top>=b.bottom || a.bottom<=b.top;
      });
    }"""), ("overlap", width)


def plan(dialog, *, production):
    form = dialog.locator(".pa-form")
    form.locator("[name=cause]").fill("Tàu chậm")
    form.locator("[name=remedy]").fill("Bổ sung ca")
    expected = form.locator("[name=expected_tons]")
    if production:
        expected.fill("200.5")
    else:
        expect(expected).to_have_count(0)
    form.locator("[name=due_date]").fill(deadline())
    form.get_by_role("button", name="Lưu phương án").click()
    expect(dialog.locator(".pa-history")).to_contain_text("Bổ sung ca")


def run(channel, output):
    errors = []

    def capture(page, name):
        if output:
            output.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=str(output / (name + ".png")))

    with sync_playwright() as tool:
        browser = tool.chromium.launch(channel=channel, headless=True)
        page, data, actions, unexpected = visit(browser, "operations", errors)
        bell = page.locator(".plan-alert-bell")
        expect(bell).to_have_text("1")
        overview = page.locator(".plan-alert-overview")
        for width in (320, 390, 768, 1121, 1440):
            no_overflow(page, width, ".plan-alert-overview")
        overview.scroll_into_view_if_needed()
        capture(page, "tong-quan")
        overview.locator(".pa-row").click()
        dialog = page.locator("dialog.plan-alert-center")
        expect(bell).to_have_text("")
        expect(dialog.locator(".pa-detail")).to_contain_text("Cấp 2")
        expect(dialog.locator(".pa-detail")).to_contain_text("Ban lãnh đạo")
        expect(dialog.locator(".pa-detail")).to_contain_text("18.000 tấn")
        capture(page, "chi-tiet")
        for width in (390, 320):
            no_overflow(page, width, ".pa-content")
            capture(page, f"chi-tiet-{width}")
        dialog.locator(".pa-ack").click()
        expect(dialog.locator(".pa-state")).to_have_text("Đã tiếp nhận")
        plan(dialog, production=True)
        expect(dialog.locator(".pa-history")).to_contain_text("200,5 tấn")
        # Keep the panel open while polling observes an outage and recovery.
        item = data['items'][0]
        production = dict(item, current_plan=item['history'][0], remedy_due=deadline())
        item.update(kind='data', production_paused=True, status='open', level=0, escalation=0,
                    reason='Chưa kết nối được.', version=4, escalation_reason=None)
        dialog.locator('.pa-reload').click()
        expect(dialog.locator('.pa-detail')).to_contain_text('Đang giữ phản hồi')
        expect(dialog.locator('[name=cause]')).to_have_value('')
        dialog.locator('[name=cause]').fill('Mất mạng')
        item.update(reason='Chưa đủ phiếu cân.', version=5)
        dialog.locator('.pa-reload').click()
        expect(dialog.locator('.pa-detail')).to_contain_text('Chưa đủ phiếu cân.')
        expect(dialog.locator('[name=cause]')).to_have_value('')
        item.update(production, production_paused=False, version=6)
        item['history'].insert(0, dict(action='plan', kind='data', at=STAMP, cause='Lỗi nguồn',
                                      remedy='Kiểm tra kết nối', message='Phương án dữ liệu.'))
        dialog.locator('.pa-reload').click()
        expect(dialog.locator('.pa-detail')).to_contain_text('Hạn khắc phục')
        expect(dialog.locator('[name=cause]')).to_have_value('Tàu chậm')
        expect(dialog.locator('[name=remedy]')).to_have_value('Bổ sung ca')
        expect(dialog.locator('[name=expected_tons]')).to_have_value('200.5')
        assert actions == ["read", "acknowledge", "plan"]
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        assert not unexpected, unexpected
        page.close()

        page, data, actions, unexpected = visit(browser, "admin", errors)
        page.locator(".plan-alert-bell").click()
        dialog = page.locator("dialog.plan-alert-center")
        expect(dialog.locator(".pa-row")).to_have_count(2)
        capture(page, "danh-sach")
        dialog.locator(".pa-check").click()
        expect(dialog.locator(".pa-success")).to_be_visible()
        dialog.locator(".pa-settings").click()
        for name, value in (("warning", "96"), ("critical", "86"), ("response_hours", "12")):
            dialog.locator(f"[name={name}]").fill(value)
        dialog.get_by_role("button", name="Lưu thiết lập").click()
        expect(dialog.locator(".pa-success")).to_contain_text("Đã lưu")
        dialog.locator(".pa-back").click()
        dialog.locator("[data-alert-id='2']").click()
        expect(dialog.locator(".pa-detail")).to_contain_text("thiếu khối lượng")
        expect(dialog.locator(".pa-metrics")).to_have_count(0)
        plan(dialog, production=False)
        dialog.locator(".pa-back").click()
        dialog.locator(".pa-tabs").get_by_text("Đã đóng").click()
        dialog.locator("[data-alert-id='3']").click()
        expect(dialog.locator(".pa-history")).to_contain_text("thay đổi phiên bản")
        expect(dialog.locator(".pa-form")).to_have_count(0)
        data["failed"] = True
        dialog.locator(".pa-reload").click()
        expect(dialog.locator(".pa-error")).to_contain_text("kết quả lưu")
        assert actions == ["check", "settings", "plan"] and not unexpected, (actions, unexpected)
        page.close()

        for role in ("leadership", "none"):
            page, _, actions, unexpected = visit(browser, role, errors, classic=role == "none")
            page.locator(".plan-alert-bell").click()
            dialog = page.locator("dialog.plan-alert-center")
            expect(dialog.locator(".pa-row")).to_have_count(1)
            expect(dialog.locator(".pa-settings,.pa-check")).to_have_count(0)
            dialog.locator(".pa-row").click()
            expect(dialog.locator(".pa-detail")).to_be_visible()
            expect(dialog.locator(".pa-form,.pa-ack")).to_have_count(0)
            expect(page.locator(".plan-alert-bell")).to_have_text("")
            assert actions == (["read"] if role == "leadership" else [])
            assert not unexpected, unexpected
            page.close()
        browser.close()
    assert not errors, errors
    print("OK: offline plan alerts, role boundaries, mobile layout, settings and responses")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default="chrome")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run(args.channel, args.output)
