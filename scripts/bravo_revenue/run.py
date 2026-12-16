"""Run from the project root with python -m scripts.bravo_revenue.run."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .model import report
from .evidence import attach_evidence
from .export_dashboard import save, save_report
from .reconcile import reconcile
from .reference import load_reference
from .source import read_sales

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def single(folder, pattern):
    files = [p for p in folder.glob(pattern) if p.is_file() and not p.name.startswith("~$")]
    if len(files) != 1:
        raise ValueError(f"Cần đúng một tệp khớp với {pattern} trong thư mục nguồn.")
    return files[0]


def render(data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    template = (HERE / "dashboard.html").read_text(encoding="utf-8")
    if template.count("__BRAVO_REPORT__") != 1:
        raise ValueError("Mẫu HTML không hợp lệ.")
    return template.replace("__BRAVO_REPORT__", payload)


def build_report(folder, year, *, trust_certificate=False, skip_diagnostics=False, unattended=False):
    """Use the same read-only inputs for scheduled refreshes and manual exports."""
    workbook = single(folder, f"*{year}*DOANH THU*.xlsx")
    inputs = [workbook]
    if not skip_diagnostics:
        inputs.extend(single(folder, pattern) for pattern in (
            f"*CUA LO*{year}*.xls", f"*BEN THUY*{year}*.xls", f"SẢN LƯỢNG {year}.xls"))

    def versions():
        return [(s.st_size, s.st_mtime_ns, s.st_ino) for s in (p.stat() for p in inputs)]

    before = versions()
    ref = load_reference(workbook, year)
    last_month = max(ref)
    if sorted(ref) != list(range(1, last_month + 1)):
        raise ValueError("Bảng doanh thu thiếu tháng trong kỳ đối chiếu.")
    diagnostics = []
    ledger = None
    if not skip_diagnostics:
        from .cl_detail import read_cl
        from .bt_detail import read_bt
        from .diagnostics import read_diagnostics
        _, cl, bt, volumes = inputs
        diagnostics = read_diagnostics(cl, bt, volumes, year, last_month=last_month)
        ledger = (read_cl(cl, year, include_office=True, last_month=last_month)
                  + read_bt(bt, year, last_month=last_month))
    # Keep months for which the business office has not supplied a reference
    # separate from the comparison period. Do not fill Excel with zeroes.
    rows = read_sales(year, 12, trust_certificate=trust_certificate, unattended=unattended)
    result = report(rows, ref, diagnostics, year, include_provisional=True)
    reconcile(rows, ledger, result)
    attach_evidence(workbook, ledger, result)
    if before != versions():
        raise ValueError("Tệp Excel đã thay đổi trong khi đọc. Cần chạy lại báo cáo.")
    result["asOf"] = datetime.now(timezone(timedelta(hours=7))).strftime("%H:%M ngày %d/%m/%Y")
    return result


def main():
    parser = argparse.ArgumentParser(description="Đối chiếu doanh thu Bravo với báo cáo Kinh doanh.")
    parser.add_argument("--folder", type=Path, default=ROOT / "Báo cáo cho phòng kinh doanh")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--trust-certificate", action="store_true",
                        help="Giữ TLS nhưng bỏ xác minh chứng chỉ trong phiên này.")
    parser.add_argument("--skip-diagnostics", action="store_true",
                        help="Chỉ đối chiếu doanh thu với file tổng hợp xlsx.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs" / "bravo-revenue")
    parser.add_argument("--json-output", type=Path,
                        help="Xuất thêm tệp JSON tổng hợp nội bộ, đặt ngoài thư mục web công khai.")
    args = parser.parse_args()
    if args.trust_certificate:
        print("Phiên này dùng TLS và bỏ xác minh chứng chỉ máy chủ.")
    result = build_report(args.folder, args.year, trust_certificate=args.trust_certificate,
                          skip_diagnostics=args.skip_diagnostics)
    months = result["months"]
    print(f"Đã đọc {len(months)} tháng, {sum(m['posted']['docs'] for m in months)} chứng từ.")
    print("Chênh trước VAT (đồng)", sum(m["posted"]["net"] - m["ref"]["net"] for m in months))
    path = args.output_dir / f"Doanh-thu-Bravo-{args.year}.html"
    save(path, render(result))
    print("Báo cáo nội bộ đã lưu tại", path)
    if args.json_output:
        save_report(args.json_output, result)
        print("Đã cập nhật dữ liệu tổng hợp cho dashboard nội bộ.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
