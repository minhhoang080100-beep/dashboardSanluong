"""One unattended refresh for Task Scheduler. Never publish a partial report."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys

from backend.business_data import MAX_BYTES, TIME_FORMAT, parse_report
from backend.business_files import RefreshError, report_lock as _lock
from . import run
from .export_dashboard import save


def _read(path):
    if path.is_symlink():
        raise RefreshError("Tệp báo cáo không được là liên kết.")
    try:
        with path.open("rb") as source:
            return source.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None


def _archive(path, original):
    folder = path.with_suffix(".archive")
    if folder.is_symlink():
        raise RefreshError("Thư mục lưu bản cũ không được là liên kết.")
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / (hashlib.sha256(original).hexdigest() + ".json")
    existing = _read(target)
    if existing is None:
        save(target, original.decode("utf-8"))
    elif existing != original:
        raise RefreshError("Bản lưu cũ bị thay đổi. Cần kiểm tra thư mục lưu trữ.")


def _check_scope(candidate, previous, year):
    months = candidate["months"]
    if candidate["year"] != year or any(not m["diag"] or "ledger" not in m for m in months):
        raise RefreshError("Sai năm hoặc thiếu bảng đối chiếu theo tháng.")
    if previous is None:
        return
    last_read = previous.get("provisionalAsOf", previous["asOf"])
    if (len(months) < len(previous["months"]) or
            datetime.strptime(candidate["asOf"], TIME_FORMAT) < datetime.strptime(last_read, TIME_FORMAT)):
        raise RefreshError("Kỳ dữ liệu bị thu hẹp hoặc thời điểm đọc cũ hơn bản hiện tại.")
    prior_months = previous["months"] + previous.get("provisional", [])
    full_period = months + candidate.get("provisional", [])
    if len(full_period) < len(prior_months):
        raise RefreshError("Thiếu kỳ Bravo đã có trong lần đọc trước.")
    for old, new in zip(prior_months, full_period):
        if any(new["posted"][key] < old["posted"][key] for key in ("docs", "lines")):
            raise RefreshError("Số chứng từ hoặc dòng đã hạch toán giảm. Cần đối chiếu thủ công.")


def _content(report):
    # Archive provisional invoice updates too. A timestamp alone needs no copy.
    data = {k: v for k, v in report.items() if k not in ("asOf", "provisionalAsOf")}
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def refresh(folder: Path, year: int, output: Path, *, trust_certificate=False):
    if output.suffix.lower() != ".json":
        raise RefreshError("Tệp đích phải có đuôi .json.")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _lock(output):
        original = _read(output)
        previous = parse_report(original) if original is not None else None
        if previous and previous["year"] != year:
            raise RefreshError("Không thay thế báo cáo của năm khác. Chọn tệp đích riêng.")
        data = run.build_report(folder, year, trust_certificate=trust_certificate, unattended=True)
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        candidate = parse_report(payload.encode("utf-8"))
        _check_scope(candidate, previous, year)
        changed = previous is None or _content(candidate) != _content(previous)
        if changed and previous is not None:
            _archive(output, original)
        # Manual exports do not acquire our lock. Check again after the SQL read.
        if _read(output) != original:
            raise RefreshError("Báo cáo đã thay đổi trong lúc đọc. Cần chạy lại.")
        if changed or candidate["asOf"] != previous["asOf"]:
            save(output, payload)
        return len(candidate["months"]), changed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cập nhật bản đối chiếu ngoại tuyến của Phòng Kinh doanh.")
    parser.add_argument("--year", required=True, type=int)
    parser.add_argument("--folder", type=Path, default=run.ROOT / "Báo cáo cho phòng kinh doanh")
    parser.add_argument("--json-output", type=Path,
                        default=run.ROOT / "outputs" / "bravo-revenue" / "business-review.json")
    parser.add_argument("--trust-certificate", action="store_true",
                        help="Bỏ xác minh chứng chỉ máy chủ trong lần chạy này.")
    args = parser.parse_args(argv)
    try:
        # Third-party workbook and SQL diagnostics can contain sensitive values.
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            count, changed = refresh(args.folder, args.year, args.json_output,
                                     trust_certificate=args.trust_certificate)
    except RefreshError as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception:
        print("Không cập nhật được báo cáo. Kiểm tra kết nối, tệp nguồn và quyền lưu.", file=sys.stderr)
        return 1
    status = "Đã cập nhật" if changed else "Số liệu không đổi"
    print(f"{status} · {count} tháng năm {args.year}.")
    return 0


if __name__ == "__main__":
    # Windows can select an ANSI code page when Task Scheduler redirects logs.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
