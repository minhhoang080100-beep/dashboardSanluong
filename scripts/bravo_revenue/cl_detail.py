"""In-memory detail of the 2026 Cửa Lò workbook, in đồng and tonnes.

One entry is a spreadsheet line, not necessarily one invoice. Never serialize the
returned lines to a public report. Service codes are provisional, especially the
001/002 split, which cannot be reconstructed from the CL bốc xếp column alone.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import re

from .diagnostics import _check_period, _label, _months, _sheet, _total_row, _value
from .model import CATEGORIES


_SERVICES = {
    "bocxep": "002", "khobai": "003", "utgn": "004", "can": "004",
    "cauben": "005", "tienich": "012", "phitienich": "012", "bcoiday": "010",
    "dien": "012", "ngoaibx": "009", "thungoaibx": "009", "dvngoaibocxep": "009",
    "dvngoaibx": "009", "xemaycau": "007", "dvbien": "010", "nuoc": "010",
    "thuenhancong": "001", "ccdc": "007", "dvkhac": "008",
    "muoncau": "?", "hotong": "?",
}
_OTHER = {
    "tiennha": "008", "hangthongqua": "012", "phuthudvkhac": "012",
    "nanghacont": "001", "diensanginternet": "012", "tiennuoc": "010",
    "phigodam": "?", "": "?",
}


def _dong(value):
    return int((value * 1000).to_integral_value(rounding=ROUND_HALF_UP))


def _one(matches, sheet):
    if len(matches) != 1:
        raise ValueError(f"{sheet} không đúng mẫu chi tiết doanh thu hoặc bị trùng.")
    return matches[0]


def _columns(sheet, header, other=False):
    labels = [_label(sheet.cell_value(header, c)) for c in range(sheet.ncols)]
    gross, last = ("tongcong", "phigodam") if other else ("tcong", "nuoc")
    start, end = (_one([c for c, v in enumerate(labels) if v == x], sheet.name)
                  for x in (gross, last))
    if start >= end or (not other and _label(sheet.cell_value(header + 1, start)) != "vnd"):
        raise ValueError(f"{sheet.name} sai vị trí cột tổng tiền.")
    columns = {}
    name = ""
    for c in range(start + 1, end + 1):
        if other:
            name = labels[c]
            codes = _OTHER
        else:
            name = labels[c] or name
            codes = _SERVICES
            if _label(sheet.cell_value(header + 1, c)) not in {"cothue", "cothue8", "kothue"}:
                raise ValueError(f"{sheet.name} sai tiêu đề thuế ở cột {c + 1}.")
        if name not in codes:
            raise ValueError(f"{sheet.name} chưa nhận diện cột dịch vụ {c + 1}.")
        columns[c] = (name, codes[name])
    return start, columns


def _invoice(sheet, row, col, warnings):
    if col is None:
        return None
    cell = sheet.cell(row, col)
    if cell.value == "":
        return None
    if cell.ctype == 1:
        return cell.value.strip() or None
    if cell.ctype == 2 and int(cell.value) == cell.value:
        return str(int(cell.value))
    warnings.append("Ô số hóa đơn không hợp lệ.")
    return None


def _factor(sheet, total, col):
    # Read the saved gross/net subtotals of this exact column and section.
    # Thu khác has different VAT rates for the same caption in VP and CL.
    if total + 2 >= sheet.nrows:
        raise ValueError(f"{sheet.name} thiếu dòng sau thuế.")
    gross = _value(sheet, total, col)
    net = _value(sheet, total + 2, col)
    if gross and net:
        for rate in (0, 5, 8, 10):
            factor = Decimal(100 + rate) / 100
            if abs(gross - factor * net) < Decimal("0.0005"):
                return factor
    return None


def _segment(sheet, month, unit, kind, first, total, layout, invoice_col, warnings):
    start, columns = layout
    rates = {c: _factor(sheet, total, c) for c in columns}
    totals = defaultdict(Decimal)
    rows = []
    for r in range(first, total):
        issues = []

        def number(c):
            try:
                return _value(sheet, r, c)
            except ValueError:
                # BIFF errors are integers too. They must never become revenue.
                issues.append(f"Cột {c + 1} có ô lỗi hoặc không phải số.")
                return None

        invoice = _invoice(sheet, r, invoice_col, issues)
        tonnes = handling = None
        if kind != "other":
            # E/G are original CL values. F/H are parallel columns, not additive.
            tonnes, handling = (number(c) for c in ((4, 6) if kind == "main" else (6, 7)))
        gross = number(start)
        parts = {c: value for c in columns if (value := number(c)) is not None}
        if not parts and gross is None and tonnes is None and handling is None and not invoice and not issues:
            continue
        amounts, before_tax = defaultdict(Decimal), defaultdict(Decimal)
        unknown = set()
        for c, value in parts.items():
            name, code = columns[c]
            if unit == "vp" and name in {"diensanginternet", "phuthudvkhac"}:
                code = "008"
            totals[c] += value
            amounts[code] += value
            if rates[c] is None and value:
                unknown.add(code)
            else:
                before_tax[code] += value / (rates[c] or 1)
        if unknown:
            issues.append("Không xác định được thuế từ tổng cột.")
        if amounts.get("?"):
            issues.append("Chưa xác định mã khoản mục.")
        if month <= 7 and kind == "main" and amounts.get("002"):
            issues.append("Bốc xếp chưa tách dịch vụ container 001.")
        balanced = gross is not None and abs(gross - sum(parts.values())) < Decimal("0.0005")
        if not balanced:
            issues.append("Thiếu tổng tiền hoặc tổng tiền khác chi tiết.")
        gross_dong = _dong(gross) if gross is not None else None
        net = _dong(sum(before_tax.values())) if parts and balanced and not unknown else None
        rows.append({
            "month": month, "unit": unit, "kind": kind, "sheet": sheet.name, "row": r + 1,
            "invoice": invoice, "gross": gross_dong, "net": net,
            "vat": gross_dong - net if net is not None else None,
            "tons": float(tonnes) if tonnes is not None else None,
            "handling": float(handling) if handling is not None else None,
            "itemsGross": {**dict.fromkeys(CATEGORIES), **{k: _dong(v) for k, v in amounts.items()}},
            "items": {**dict.fromkeys(CATEGORIES),
                      **{k: _dong(v) for k, v in before_tax.items() if k not in unknown}},
            "serviceColumns": sum(v != 0 for v in parts.values()),
            "estimated": True, "warnings": issues,
        })
    for c, value in totals.items():
        saved = _value(sheet, total, c)
        if saved is None or abs(value - saved) >= Decimal("0.0005"):
            warnings.append(f"Tổng cột {c + 1} khác chi tiết, giữ các dòng nguồn.")
    if rows:
        rows[0]["warnings"].extend(warnings)
    return rows


def _other(book, month, include_office):
    year = "(2025|2026)" if month == 3 else "2026"
    name = _one([n for n in book.sheet_names() if re.fullmatch(f"thukhact0?{month}{year}", _label(n))],
                f"Thu khác tháng {month}")
    sheet = book.sheet_by_name(name)
    _check_period(sheet, month)
    header = _one([r for r in range(min(sheet.nrows, 10)) if _label(sheet.cell_value(r, 1)) == "noidung"],
                  name)
    layout = _columns(sheet, header, other=True)
    for label, unit in (("vanphong", "vp"), ("cualo", "cl")):
        if unit == "vp" and not include_office:
            continue
        first = _one([r for r in range(header + 1, sheet.nrows)
                      if _label(sheet.cell_value(r, 1)) == label], name)
        total = next((r for r in range(first + 1, sheet.nrows)
                      if _label(sheet.cell_value(r, 1)) in {"cong", "cualo", "tongcong"}), None)
        if total is None or _label(sheet.cell_value(total, 1)) != "cong":
            raise ValueError(f"{name} thiếu dòng cộng của {label}.")
        invoice = 3 if _label(sheet.cell_value(first, 3)) == "shd" else None
        warnings = [f"{name} có tên trang ghi năm 2025."] if "2025" in name else []
        yield from _segment(sheet, month, unit, "other", first + 1, total, layout, invoice, warnings)


def read_cl(path, year: int, *, include_office: bool = False, last_month: int = 10) -> list[dict]:
    """Read only cached lines, retaining duplicates, blanks, negatives and source locations."""
    months = _months(year, last_month)
    import xlrd

    result = []
    with xlrd.open_workbook(str(path), on_demand=True) as book:
        for month in months:
            for source, kind in (("CL", "main"), ("C5", "c5")):
                warnings = []
                sheet = _sheet(book, source, month, warnings)
                invoice = 1 if kind == "c5" else None
                labels = [_label(sheet.cell_value(4, c)) for c in ((5, 7) if kind == "main" else (6, 7))]
                if labels != ["tq", "bx"] or (invoice and
                        [_label(sheet.cell_value(r, invoice)) for r in (3, 4)] != ["so", "hd"]):
                    raise ValueError(f"{sheet.name} sai cột tấn hoặc số hóa đơn.")
                result.extend(_segment(sheet, month, source.lower(), kind, 5, _total_row(sheet),
                                       _columns(sheet, 3), invoice, warnings))
            result.extend(_other(book, month, include_office))
    return result
