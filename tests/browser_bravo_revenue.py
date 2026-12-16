"""Exercise an already generated local report. No database or web service required."""
import argparse
import csv
import io
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def money(amount):
    return f"{amount:,}".replace(",", ".")


def check(page, report):
    errors, requests = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda req: requests.append(req.url))
    page.goto(report.as_uri())
    data = json.loads(page.locator("#data").text_content())
    months = data["months"]
    assert len(months) == page.locator(".bar").count()
    for mode in ("issued", "posted"):
        page.locator(f'[data-mode="{mode}"]').click()
        for m in months:
            page.select_option("#period", str(m["month"]))
            values = page.locator(".metric strong").all_text_contents()
            assert [v.lstrip("+") for v in values] == list(map(money, [
                m[mode]["net"], m["ref"]["net"], m[mode]["net"] - m["ref"]["net"], m[mode]["docs"]
            ]))
            assert page.locator("#compare tfoot td").first.inner_text() == money(m[mode]["net"] + m[mode]["vat"])
        page.click("#reset")
        assert page.locator(".metric strong").first.inner_text() == money(sum(m[mode]["net"] for m in months))
        initial = page.locator("#detailTable tfoot").inner_text()
        page.select_option("#grouping", "combined")
        assert page.locator("#detailTable tfoot").inner_text() == initial
        assert "001 + 002" in page.locator("#detailTable tbody").inner_text()
        page.select_option("#grouping", "source")
        if page.is_visible("#trace"):
            page.click("#trace summary")
            for row in page.locator("#trace tbody tr").all():
                delta, part, rest = [int(x.replace(".", "")) for x in row.locator("td").all_text_contents()[:3]]
                assert delta - part == rest
            page.click("#trace summary")
        for unit in ("cl", "bt", "vp", ""):
            page.select_option("#unit", unit)
            actual = page.locator("#detailTable tfoot td").all_text_contents()
            expected = sum(m["ref"]["units"][unit] + (m["ref"]["units"]["c5"] if unit == "cl" else 0)
                           if unit else m["ref"]["net"] for m in months)
            assert actual[1] == money(expected)
    page.locator(".bar").first.press("Enter")
    assert page.input_value("#period") == "1"
    page.locator(".bar").first.press("Enter")
    assert page.input_value("#period") == ""
    for button in page.locator("[data-tab]:visible").all():
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        if button.get_attribute("data-tab") not in ("shift", "issues"):
            assert page.locator("#detailTable tbody tr").count() > 0
        with page.expect_download(timeout=5000) as event:
            page.click("#csv")
        raw = event.value.path().read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf")
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
        assert rows[0][0] in page.inner_text("#context")
        assert rows[1] == page.locator("#detailTable thead th").all_text_contents()
        assert len(rows) == page.locator("#detailTable tbody tr").count() + 4
        if button.get_attribute("data-tab") == "items":
            assert int(rows[-2][1]) == sum(m["posted"]["net"] for m in months)
        if button.get_attribute("data-tab") == "goods":
            for i, key in ((1, "lines"), (2, "net"), (3, "vat")):
                assert sum(int(row[i]) for row in rows[2:-2]) == sum(m["posted"][key] for m in months)
        if button.get_attribute("data-tab") == "issues":
            page.select_option("#issueChoice", "all")
            assert page.locator("#detailTable tbody tr").count() == sum(len(m["ledger"]["issues"]) for m in months)
            page.select_option("#issueChoice", "priority")
        for width in (360, 390, 768, 1100, 1366):
            page.set_viewport_size({"width": width, "height": 850})
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            if width < 400:
                assert page.evaluate("[...document.querySelectorAll('.scroll')].every(s=>s.scrollWidth<=s.clientWidth)")
        page.emulate_media(media="print")
        assert page.locator("#details").is_visible()
        assert not page.locator("#csv").is_visible()
        page.emulate_media(media="screen")
    assert not errors, errors
    assert all(url.startswith(("file:", "blob:")) for url in requests)
    print("OK", len(months), "months,", page.locator("[data-tab]:visible").count(), "tables")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--channel", default=None)
    args = parser.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel, headless=True)
        try:
            check(browser.new_page(), args.file.resolve(strict=True))
        finally:
            browser.close()
