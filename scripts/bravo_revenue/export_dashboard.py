"""Export the offline aggregate to the private dashboard without SQL or a browser."""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path

from backend.business_files import save
from backend.business_data import MAX_BYTES, parse_report


class _ReportHTML(HTMLParser):
    """Only the single inert script#data block is an input."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.reading = False
        self.content = None

    def handle_starttag(self, tag, attrs):
        if ("id", "data") not in attrs:
            return
        if (tag != "script" or self.content is not None or len(attrs) != 2
                or ("type", "application/json") not in attrs):
            raise ValueError("Khối dữ liệu HTML bị trùng hoặc không đúng mẫu.")
        self.content = []
        self.reading = True

    def handle_data(self, data):
        if self.reading:
            self.content.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading = False


def extract_report(path: Path) -> dict:
    with path.open("rb") as handle:
        html = handle.read(2 * MAX_BYTES + 1)
    if len(html) > 2 * MAX_BYTES:
        raise ValueError("Tệp HTML vượt giới hạn kích thước.")
    parser = _ReportHTML()
    parser.feed(html.decode("utf-8-sig"))
    parser.close()
    if parser.reading or not parser.content:
        raise ValueError("Không tìm thấy khối dữ liệu HTML hoàn chỉnh.")
    return parse_report("".join(parser.content).encode("utf-8"))


def save_report(path: Path, data: dict):
    if path.suffix.lower() != ".json":
        raise ValueError("Tệp báo cáo nội bộ phải có đuôi .json.")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    parse_report(payload.encode("utf-8"))
    save(path, payload)


def main():
    parser = argparse.ArgumentParser(description="Trích dữ liệu tổng hợp từ báo cáo HTML Bravo có sẵn.")
    parser.add_argument("--from-html", type=Path, required=True)
    parser.add_argument("--json-output", type=Path, required=True,
                        help="Tệp JSON nội bộ, đặt ngoài thư mục web công khai.")
    args = parser.parse_args()
    if args.from_html.resolve() == args.json_output.resolve():
        raise ValueError("Đầu ra phải khác tệp nguồn.")
    result = extract_report(args.from_html)
    save_report(args.json_output, result)
    print(f"Đã xuất báo cáo nội bộ gồm {len(result['months'])} tháng năm {result['year']}.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
