"""Read cached values from the 2026 business-office XLS templates only.

The C5 amounts are candidates for comparison, not automatic invoice exclusions.
No customer names, invoice numbers or raw worksheet rows leave the reader.
"""
from contextlib import ExitStack
from decimal import Decimal, ROUND_HALF_UP
import re
import unicodedata


def _label(value):
    text = unicodedata.normalize("NFKD", str(value).lower().replace("đ", "d"))
    return re.sub("[^a-z0-9]", "", text)


def _months(year, last_month):
    if type(year) is not int or year != 2026:
        raise ValueError("Chỉ hỗ trợ mẫu sổ chi tiết năm 2026.")
    if type(last_month) is not int or not 1 <= last_month <= 12:
        raise ValueError("Tháng kết thúc phải là số nguyên từ 1 đến 12.")
    return range(1, last_month + 1)


def _check_period(sheet, month):
    # The original ten months have known stale headings, retained as warnings.
    # Beyond that sample, a new tab may still be a copy from a different year.
    if month <= 10:
        return
    titles = [_label(sheet.cell_value(r, 0)) for r in range(min(sheet.nrows, 4))]
    periods = [tuple(map(int, p)) for t in titles for p in re.findall(r"thang(\d{1,2})nam(\d{4})", t)]
    if periods != [(month, 2026)]:
        raise ValueError(f"Tiêu đề {sheet.name} chưa xác nhận đúng kỳ tháng {month}/2026.")


def _sheet(book, kind, month, warnings):
    # Only two tabs of this 2026 sample have legacy 2025 names in this period.
    years = "(?:2025|2026)" if (kind, month) in {("CL", 3), ("C5", 10)} else "2026"
    prefix = {"CL": "t", "BT": "t", "C5": "c5t", "SL": "slt?"}[kind]
    pattern = f"{prefix}0?{month}" + ("" if kind == "SL" else years)
    matches = [n for n in book.sheet_names() if re.fullmatch(pattern, _label(n))]
    if len(matches) != 1:
        raise ValueError(f"Không xác định được một trang {kind} duy nhất cho tháng {month}.")
    sheet = book.sheet_by_name(matches[0])
    if sheet.nrows < 6 or sheet.ncols < (5 if kind == "SL" else 11):
        raise ValueError(f"Trang {sheet.name} không đủ cột hoặc dòng theo mẫu.")
    _check_period(sheet, month)
    title = _label(sheet.cell_value(2 if kind == "SL" else 1, 0))
    period = re.search(r"thang(\d{1,2})nam(\d{4})", title)
    if "2025" in sheet.name:
        warnings.append(f"{kind} · {sheet.name} có tên trang ghi năm 2025.")
    if not period:
        warnings.append(f"{kind} · {sheet.name} thiếu kỳ trong tiêu đề.")
    elif tuple(map(int, period.groups())) != (month, 2026):
        warnings.append(f"{kind} · {sheet.name} có tiêu đề ghi {period[1]}/{period[2]}.")
    return sheet


def _total_row(sheet):
    totals = [r for r in range(5, sheet.nrows)
              if any(_label(sheet.cell_value(r, c)) == "tongcong" for c in (1, 3))]
    if len(totals) != 1:
        raise ValueError(f"Không xác định được dòng Tổng cộng của {sheet.name}.")
    return totals[0]


def _numbers(sheet, col, start, end):
    import xlrd

    for cell in sheet.col_slice(col, start, end):
        if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK) or cell.value == "":
            continue
        if cell.ctype != xlrd.XL_CELL_NUMBER:
            raise ValueError(f"{sheet.name} có ô lỗi hoặc không phải số trong cột {xlrd.colname(col)}.")
        yield Decimal(str(cell.value))


def _value(sheet, row, col):
    return next(_numbers(sheet, col, row, row + 1), None)


def _integer(sheet, row, col):
    value = _value(sheet, row, col)
    if value is None:
        return None
    if value != int(value):
        raise ValueError(f"{sheet.name} có số lẻ tại chỉ tiêu cần số nguyên.")
    return int(value)


def _gross(sheet, warnings):
    cols = [c for c in (9, 10) if _label(sheet.cell_value(3, c)) == "tcong"
            and _label(sheet.cell_value(4, c)) == "vnd"]
    if len(cols) != 1:
        raise ValueError(f"Không xác định được cột tổng tiền Cầu 5 của {sheet.name}.")
    end = _total_row(sheet)
    # The source unit is 1,000 VND. Preserve equal amounts on distinct rows.
    raw = list(_numbers(sheet, cols[0], 5, end))
    total = _value(sheet, end, cols[0])
    if total is None or abs(sum(raw) - total) >= Decimal("0.0005"):
        raise ValueError(f"{sheet.name} chưa khớp tổng tiền Cầu 5, cần kiểm tra lại tệp.")
    if any(v < 0 for v in raw):
        warnings.append(f"{sheet.name} có dòng âm không đưa vào danh sách so khớp.")
    return [int((v * 1000).to_integral_value(rounding=ROUND_HALF_UP)) for v in raw if v > 0]


def _tons(sheet, is_cl, warnings):
    # CL has paired E/F columns. E is the original TQ column, not additive to F.
    # BT shifts from E to G when invoice information precedes the vessel column.
    col = 4 if is_cl or _label(sheet.cell_value(3, 1)) == "tentau" else 6
    header = _label(sheet.cell_value(3, col))
    if header not in ("tan", "tantq") and not (is_cl and _label(sheet.cell_value(4, 5)) == "tq"):
        raise ValueError(f"Không xác định được cột tấn thông qua của {sheet.name}.")
    start = 5 if is_cl or _label(sheet.cell_value(4, col)) == "tq" else 4
    end = _total_row(sheet)
    values = list(_numbers(sheet, col, start, end))
    if not values:
        return None
    total = sum(values)
    saved = _value(sheet, end, col)
    if saved is None or abs(total - saved) > Decimal("0.000001"):
        warnings.append(f"{sheet.name} có tổng tấn khác chi tiết, đang dùng tổng các dòng.")
    if is_cl:
        other = _value(sheet, end, 5)
        if other is not None and abs(total - other) > Decimal("0.000001"):
            warnings.append(f"{sheet.name} có hai cột tấn thông qua khác nhau, đang dùng cột E.")
    return float(total)


_FLOWS = {
    "hangxuatkhau": "Xuất khẩu", "hangnhapkhau": "Nhập khẩu", "hangquacanh": "Quá cảnh",
    "hangnoidia": None, "xuatnoi": "Xuất nội", "nhapnoi": "Nhập nội",
}


def _cargo(sheet, warnings):
    # The row numbers move and a few items lack an ordinal. Read the labels in B.
    rows = []
    flow = None
    for r in range(6, sheet.nrows):
        name = " ".join(str(sheet.cell_value(r, 1)).split())
        label = _label(name)
        if _label(sheet.cell_value(r, 0)) == "ii" or label == "tongsanluongxepdo":
            break
        if label in _FLOWS:
            flow = _FLOWS[label]
            continue
        if not label or not flow:
            if any(sheet.cell_value(r, c) != "" for c in (2, 3, 4)):
                warnings.append(f"{sheet.name} dòng {r + 1} thiếu tên hoặc hướng hàng.")
            continue
        cl, bt, total = (_value(sheet, r, c) for c in (2, 3, 4))
        if total is None:
            warnings.append(f"{sheet.name} dòng {r + 1} thiếu tổng tấn mặt hàng.")
        elif sum(v for v in (cl, bt) if v is not None) != total:
            warnings.append(f"{sheet.name} dòng {r + 1} lệch tổng tấn hai xí nghiệp.")
        rows.append(dict(flow=flow, name=name, cl=cl, bt=bt, total=total))
    else:
        warnings.append(f"{sheet.name} thiếu mốc kết thúc phần sản lượng thông qua.")

    for c, key, scope in ((2, "cl", "Cửa Lò"), (3, "bt", "Bến Thủy"), (4, "total", "toàn cảng")):
        values = [row[key] for row in rows if row[key] is not None]
        expected = _value(sheet, 5, c)
        if expected is None or not values:
            warnings.append(f"{sheet.name} thiếu số liệu đối chiếu tấn {scope}.")
        elif sum(values) != expected:
            warnings.append(f"{sheet.name} tổng mặt hàng lệch tổng tấn {scope}.")
    return [{k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()} for row in rows]


def read_diagnostics(cl_path, bt_path, volume_path, year, *, last_month=10):
    """Check January through the requested month without refreshing Excel links."""
    months = _months(year, last_month)
    import xlrd

    with ExitStack() as stack:
        cl, bt, volume = (stack.enter_context(xlrd.open_workbook(str(p), on_demand=True))
                          for p in (cl_path, bt_path, volume_path))
        names = [n for n in volume.sheet_names() if _label(n) == "contteu"]
        if len(names) != 1:
            raise ValueError("Cần đúng một trang Cont - Teu trong sổ sản lượng.")
        teu = volume.sheet_by_name(names[0])
        if teu.ncols < 4 or teu.nrows < last_month + 2:
            raise ValueError(f"Trang Cont - Teu thiếu cột hoặc dòng đến tháng {last_month}.")
        result = []
        for month in months:
            warnings = []
            c5 = _sheet(cl, "C5", month, warnings)
            cl_sheet = _sheet(cl, "CL", month, warnings)
            bt_sheet = _sheet(bt, "BT", month, warnings)
            report = _sheet(volume, "SL", month, warnings)
            if [_label(report.cell_value(r, c)) for r, c in ((4, 2), (4, 3), (5, 1))] != [
                "cualo", "benthuy", "sanluonghangthongqua"
            ]:
                raise ValueError(f"{report.name} không đúng mẫu sản lượng thông qua.")
            if _label(teu.cell_value(month + 1, 0)) != f"thang{month}" or _label(teu.cell_value(1, 3)) != "tong":
                raise ValueError(f"Không xác định được tổng TEU tháng {month}.")
            result.append({
                "month": month,
                "c5Gross": _gross(c5, warnings),
                "c5Sheet": c5.name,
                "clTons": _tons(cl_sheet, True, warnings),
                "btTons": _tons(bt_sheet, False, warnings),
                "reportCL": _integer(report, 5, 2),
                "reportBT": _integer(report, 5, 3),
                "teu": _integer(teu, month + 1, 3),
                "cargo": _cargo(report, warnings),
                "warnings": warnings,
            })
        return result
