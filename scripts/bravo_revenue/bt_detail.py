"""Read Bến Thủy's 2026 cached XLS entries, without customer data.

The sheets store amounts including VAT in thousands of đồng. Only column
totals have VAT. Per-line net, VAT and item allocations are estimates using
the rates in this template, not tax amounts from individual invoices.
"""
from decimal import Decimal, ROUND_HALF_UP
import re

from .diagnostics import _check_period, _label, _months, _value
from .model import CATEGORIES


# Template crosswalk before any manual monthly reclassifications.
_CODES = {
    "bocxep": "002", "xemaycau": "002",
    "khobai": "003", "khobai8": "003", "khobai10": "003",
    "quacan": "004", "utgn": "004", "cauben": "005",
    "ngoaibx": "009", "thungoaibx": "009",
    "bcoiday": "010", "dorac": "010",
    "tienich": "012", "dien": "012", "nuoc": "012", "phixech": "012",
    "hangthongqua": "012", "diensanginternet": "012",
}
_OTHER = {"tiennha", "hangthongqua", "phuthudvkhac", "nanghacont",
          "diensanginternet", "tiennuoc", "phigodam"}


def _vnd(value):
    return None if value is None else int((value * 1000).to_integral_value(rounding=ROUND_HALF_UP))


def _one(sheet, candidates, label):
    found = list(candidates)
    if len(found) != 1:
        raise ValueError(f"{sheet.name} cần đúng một {label}.")
    return found[0]


def _layout(sheet, other):
    def text(r, c):
        return _label(sheet.cell_value(r, c))

    row = _one(sheet, (r for r in range(min(8, sheet.nrows)) if text(r, 0) in {"tt", "stt"}), "hàng tiêu đề")
    headers = [text(row, c) for c in range(sheet.ncols)]
    gross = _one(sheet, (c for c, h in enumerate(headers) if h == "tongcong"), "cột Tổng cộng")
    invoice = next((c for c, h in enumerate(headers[:gross]) if h in {"shd", "sohd", "sohoadon"}
                    or (h == "so" and headers[c+1] == "noi")), None)
    tons = handling = None
    if other:
        start = row + 2
        stop = _one(sheet, (c for c, h in enumerate(headers) if h == "phigodam"), "cột Phí gỗ dăm") + 1
        if set(headers[gross+1:stop]) != _OTHER:
            raise ValueError(f"{sheet.name} thay đổi cột Thu khác.")
    else:
        stop = _one(sheet, (c for c, h in enumerate(headers) if h == "bt"), "cột BT")
        weights = [c for c, h in enumerate(headers[:gross]) if h in {"tan", "tantq", "tanbx"}]
        if len(weights) != 2:
            raise ValueError(f"{sheet.name} thiếu cột tấn thông qua hoặc tấn bốc xếp.")
        split = any(text(row+1, c) in {"tq", "bx"} for c in weights)
        start = row + 1 + int(split)
        if split:
            for c in weights:
                headers[c] += text(row+1, c)
            for c in range(gross+1, stop):
                if headers[c] in {"dvkhac", ""}:
                    headers[c] = text(row+1, c)
        if [headers[c] for c in weights] == ["tan", "tan"]:  # July single-line header
            tons, handling = weights
        else:
            tons = _one(sheet, (c for c in weights if headers[c] == "tantq"), "cột tấn TQ")
            handling = _one(sheet, (c for c in weights if headers[c] == "tanbx"), "cột tấn BX")
        if "bocxep" not in headers[gross+1:stop] or any(h not in _CODES for h in headers[gross+1:stop]):
            raise ValueError(f"{sheet.name} thay đổi cột dịch vụ.")
    cols = dict(enumerate(headers[gross+1:stop], gross+1))
    if len(set(cols.values())) != len(cols):
        raise ValueError(f"{sheet.name} trùng tên cột dịch vụ.")
    end = _one(sheet, (r for r in range(start, sheet.nrows)
                       if any(text(r, c) in {"cong", "tongcong"} for c in (1, 3))), "dòng cộng")
    return start, end, invoice, tons, handling, gross, cols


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


def _read_sheet(sheet, month, kind):
    start, end, inv, tq, bx, total, cols = _layout(sheet, kind == "other")
    rates = {c: Decimal("1.10" if h == "khobai10" else "1.08") for c, h in cols.items()}
    uncertain = set()
    for c, rate in rates.items():
        amount = _value(sheet, end, c)
        tax = _value(sheet, end+1, c) if end+1 < sheet.nrows else None
        if amount and (tax is None or abs(amount - amount / rate - tax) >= Decimal("0.0005")):
            uncertain.add(c)
    for r in range(start, end):
        warnings = []

        def number(c):
            try:
                return _value(sheet, r, c) if c is not None else None
            except ValueError:
                warnings.append(f"Cột {c+1} có ô lỗi hoặc không phải số.")
                return None

        invoice = _invoice(sheet, r, inv, warnings)
        tons, handling, gross = number(tq), number(bx), number(total)
        values = {c: number(c) for c in cols}
        # Empty templates contain pre-filled SUM formulas returning zero.
        if (not warnings and not gross and not invoice and tons is None and handling is None
                and all(v is None for v in values.values())
                and not (sheet.cell_value(r, 0) != "" and sheet.cell_value(r, 1) != "")):
            continue
        items = dict.fromkeys(CATEGORIES)
        inclusive = items.copy()
        unknown = set()
        for c, amount in values.items():
            if amount is None:
                continue
            code = _CODES.get(cols[c])
            if code is None:
                if amount:
                    warnings.append(f"Chưa phân loại cột {cols[c]}.")
                continue
            if amount and c in uncertain:
                warnings.append(f"VAT tổng cột {cols[c]} lệch thuế suất mẫu.")
                unknown.add(code)
            items[code] = (items[code] or 0) + amount / rates[c]
            inclusive[code] = (inclusive[code] or 0) + amount
        raw = [v for v in values.values() if v is not None]
        if gross is None or not raw or abs(gross - sum(raw)) >= Decimal("0.0005"):
            warnings.append("Thiếu hoặc lệch tổng tiền và phân bổ dịch vụ.")
        net = None if warnings else _vnd(sum(v for v in items.values() if v is not None))
        yield {
            "month": month, "unit": "bt", "kind": kind, "sheet": sheet.name, "row": r+1,
            "invoice": invoice, "gross": _vnd(gross), "net": net,
            "vat": _vnd(gross) - net if net is not None else None,
            "items": {k: None if k in unknown else _vnd(v) for k, v in items.items()},
            "itemsGross": {k: _vnd(v) for k, v in inclusive.items()},
            "tons": float(tons) if tons is not None else None,
            "handling": float(handling) if handling is not None else None,
            "serviceColumns": sum(v != 0 for v in raw),
            "estimated": True, "warnings": warnings,
        }


def read_bt(path, year, *, last_month=10) -> list[dict]:
    """Read one main and one Thu khác sheet per month, in memory only."""
    months = _months(year, last_month)
    import xlrd

    entries = []
    with xlrd.open_workbook(str(path), on_demand=True) as book:
        for month in months:
            for kind, prefix in (("main", "t"), ("other", "thukhact")):
                names = [name for name in book.sheet_names()
                         if re.fullmatch(f"{prefix}0?{month}{year}", _label(name))]
                if len(names) != 1:
                    raise ValueError(f"Cần đúng một trang Bến Thủy {kind} tháng {month}.")
                sheet = book.sheet_by_name(names[0])
                _check_period(sheet, month)
                entries.extend(_read_sheet(sheet, month, kind))
    return entries
