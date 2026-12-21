"""Export the selected Bravo snapshot without importing office workbooks."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from textwrap import wrap

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

if __package__:
    from .business_data import TIME_FORMAT
    from .bravo.model import PUBLISHED
    from .business_goods import MISSING, PRIMARY_GROUPS, TEMPLATE_TYPES, classify_goods, row_sort_key
else:
    from business_data import TIME_FORMAT
    from bravo.model import PUBLISHED
    from business_goods import MISSING, PRIMARY_GROUPS, TEMPLATE_TYPES, classify_goods, row_sort_key


MODES = {"posted": "Chứng từ đã hạch toán", "issued": "Hóa đơn đã phát hành"}
BLANK_SOURCE = "Trống tên trên Bravo"
UNITS = ("vp", "cl", "other", "bt")
NUMBER = "#,##0.000"
RULE = Side(style="thin", color="AEC0C9")
GRID = Border(left=RULE, top=RULE, right=RULE, bottom=RULE)
FONTS = {
    "title": Font(name="Times New Roman", size=14, bold=True, color="233B50"),
    "header": Font(name="Times New Roman", size=12, bold=True, color="233B50"),
    "total": Font(name="Times New Roman", size=12, bold=True, color="233B50"),
    "detail": Font(name="Times New Roman", size=12, color="18232E"),
    "note": Font(name="Times New Roman", size=12, color="18232E", italic=True),
    "attention": Font(name="Times New Roman", size=12, color="78430E", bold=True),
}
FILLS = {
    "header": PatternFill("solid", fgColor="E2EDF1"),
    "total": PatternFill("solid", fgColor="F0F5F6"),
    "attention": PatternFill("solid", fgColor="FFF2D8"),
}


def _write(sheet, row, col, value, *, span=1, height=1, style="detail", align="center", fmt=None):
    if span > 1 or height > 1:
        sheet.merge_cells(start_row=row, start_column=col, end_row=row + height - 1,
                          end_column=col + span - 1)
    cell = sheet.cell(row, col, value)
    if isinstance(value, str):
        # Keep source names literal even if Excel recognizes a formula or error.
        cell.data_type = "s"
    cell.font = FONTS[style]
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=fmt is None)
    if fmt:
        cell.number_format = fmt
    if style in {"header", "detail", "total"}:
        cell.border = GRID
    if style in FILLS:
        cell.fill = FILLS[style]


def _base_sheet(book, name, widths):
    sheet = book.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "C6"
    sheet.print_title_rows = "1:5"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.page_margins = PageMargins(left=.25, right=.25, top=.25, bottom=.25)
    for i, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    for i, h in enumerate([24, 23, 23, 26, 33], 1):
        sheet.row_dimensions[i].height = h
    _write(sheet, 1, 1, "CÔNG TY CỔ PHẦN", span=2, style="title")
    _write(sheet, 2, 1, "CẢNG NGHỆ TĨNH", span=2, style="title")
    return sheet


def _sheet(book, name, title, report, mode, month, unit):
    sheet = _base_sheet(book, name, [7, 44] + [19] * 10)
    _write(sheet, 1, 3, title, span=10, style="title")
    _write(sheet, 2, 3, f"THÁNG {month:02d} NĂM {report['year']}", span=10, style="title")
    _write(sheet, 3, 1, f"Bravo. {MODES[mode]}. Cập nhật lúc {report['asOf']}. "
           "Số liệu gốc chưa gồm điều chỉnh trên dashboard.", span=9, style="note", align="left")
    _write(sheet, 3, 10, unit, span=3, style="note", align="right")
    _write(sheet, 4, 1, "TT", height=2, style="header")
    return sheet


def _row(sheet, row, code, label, amounts, *, total=False, counts=()):
    style = "total" if total else "detail"
    sheet.row_dimensions[row].height = 19 * max(1, len(wrap(label, width=32)))
    _write(sheet, row, 1, code, style=style, fmt="@" if isinstance(code, str) else None)
    _write(sheet, row, 2, label, style=style, align="left")
    for col, amount in enumerate(amounts, 3):
        _write(sheet, row, col, amount, align="right", fmt=NUMBER, style=style)
    for col, count in enumerate(counts, 3 + len(amounts)):
        _write(sheet, row, col, count, align="right", fmt="#,##0", style=style)


def _note(sheet, row, text, *, attention=False):
    sheet.row_dimensions[row].height = 22 * max(1, len(wrap(text, width=145)))
    _write(sheet, row, 1, text, span=12, style="attention" if attention else "note", align="left")


def _dong(amount):
    return f"{amount:,}".replace(",", ".") + " đồng"


def _revenue_notes(stats):
    """Describe this month's source flags without adding numeric rows to the ledger."""
    if stats.get("taxMismatch"):
        difference = stats.get("vatDelta")
        detail = (f"VAT các dòng trừ VAT đầu chứng từ bằng {_dong(difference)}."
                  if difference is not None else "Chưa có số chênh lệch.")
        yield f"Tháng này có {stats['taxMismatch']} chứng từ lệch VAT. {detail} Báo cáo sử dụng VAT theo dòng."
    if stats.get("vatOnlyCount"):
        tax = stats.get("vatOnly")
        amount = _dong(tax) if tax is not None else "thuế của các chứng từ này"
        yield (f"Trong phạm vi báo cáo tháng này, {stats['vatOnlyCount']} chứng từ chỉ phát sinh VAT (tiền trước VAT bằng 0). "
               f"Tổng thuế đã gồm {amount}.")
    statuses = stats.get("invoiceStatuses") or {}
    pending = statuses.get("0")
    if pending and pending["docs"]:
        yield (f"Tổng tháng đã gồm {pending['docs']} chứng từ chưa phát hành (mã 0), "
               f"với {_dong(pending['net'])} trước VAT.")
    issued = [statuses[str(k)] for k in PUBLISHED if str(k) in statuses]
    missing = sum(group["missingNumbers"] for group in issued)
    if missing:
        matches = sum(group["matchingReferences"] for group in issued)
        note = (f"Trong {missing} chứng từ đã phát hành trống số hóa đơn điện tử trên Bravo, "
                f"{matches} có số chứng từ trùng số đính kèm.")
        if matches < missing:
            note += f" Cần kiểm tra thêm {missing - matches} chứng từ còn lại."
        yield note


def _revenue(periods):
    """Keep amounts in whole đồng until the final template unit conversion."""
    data = defaultdict(dict)
    for period in periods:
        for code, units in period["byCode"].items():
            for site, (net, vat) in units.items():
                unit = "cl" if site == "c5" else site
                for key, amount in [(code, net), ("net", net), ("vat", vat), ("gross", net + vat)]:
                    data[key][unit] = data[key].get(unit, 0) + amount
    return data


def _revenue_row(data, key):
    amounts = data.get(key, {})
    values = [amounts.get(unit) for unit in UNITS]
    values.append(sum(amounts.values()) if amounts or key in ("gross", "net", "vat") else None)
    return [Decimal(v) / 1000 if v is not None else None for v in values]


def _revenue_sheet(book, report, mode, month, periods):
    sheet = _sheet(book, f"T{month:02d}.{report['year']}", "BẢNG TỔNG HỢP DOANH THU THEO KHOẢN MỤC",
                   report, mode, month, "Đơn vị tính 1.000 đồng")
    _write(sheet, 4, 2, "KHOẢN MỤC", height=2, style="header")
    for start, title in [(3, f"THÁNG {month:02d}"), (8, f"LŨY KẾ ĐẾN THÁNG {month:02d}")]:
        _write(sheet, 4, start, title, span=5, style="header")
        for i, label in enumerate(["Văn phòng", "XN Cửa Lò", "Thu khác", "XN Bến Thủy", "Cộng"]):
            _write(sheet, 5, start + i, label, style="header")
    current, cumulative = _revenue(periods[-1:]), _revenue(periods)
    rows = [("gross", "Tổng doanh thu sau VAT"), ("vat", "Trong đó thuế VAT"),
            ("net", "Doanh thu trước VAT"), *sorted(report["labels"].items())]
    if "?" in cumulative:
        rows.append(("?", "Chưa xác định khoản mục"))
    for row, (key, label) in enumerate(rows, 6):
        values = _revenue_row(current, key) + _revenue_row(cumulative, key)
        _row(sheet, row, ("I", "*", "*")[row - 6] if row <= 8 else key, label, values, total=row <= 8)
    _note(sheet, 6 + len(rows), "Cửa Lò gồm Bến số 5. Cột Cộng đã gồm thu khác thuộc nhóm tài khoản 711 chưa phân bổ cho xí nghiệp.")
    for row, text in enumerate(_revenue_notes(periods[-1]), 7 + len(rows)):
        _note(sheet, row, text, attention=True)
    service = (periods[-1].get("cargoReview") or {}).get("service")
    if service and service["lines"]:
        _note(sheet, sheet.max_row + 1, f"Doanh thu tháng {month:02d} đã gồm {service['lines']} dòng dịch vụ "
              f"không cần gắn mặt hàng ({_dong(service['net'])} trước VAT).")


def _quantities(periods):
    """Accumulate known service quantities, preserving measured zeros and gaps."""
    goods = defaultdict(dict)
    for period in periods:
        for name, item in period["audit"]["goods"].items():
            qty = item["tonQty"]
            missing = item.get("tonBreakdown", {}).get("unknownQty")
            if qty is None and not missing:
                continue
            row = goods[name]
            if missing is not None:
                row["missing"] = row.get("missing", 0) + missing
            if qty is None:
                continue
            row["total"] = row.get("total", 0) + Decimal(str(qty))
            # Older snapshots have only the overall tonnage. Never guess a site.
            units = item.get("tonByUnit") or {"other": qty}
            for unit, amount in units.items():
                key = unit if unit in ("cl", "bt") else "other"
                row[key] = row.get(key, 0) + Decimal(str(amount))
    return goods


def _totals(goods):
    result = {}
    for row in goods.values():
        for key, value in row.items():
            result[key] = result.get(key, 0) + value
    return result


def _quantity_row(sheet, row, code, name, current, cumulative, *, total=False):
    amounts = [data.get(k) for data in (current, cumulative) for k in ("cl", "bt", "total")]
    amounts.extend([current.get("other"), cumulative.get("other")])
    _row(sheet, row, code, name, amounts, total=total,
         counts=(current.get("missing"), cumulative.get("missing")))


def _cargo_note(stats, month, current):
    """Review groups are subsets of the monthly goods, never additional quantities."""
    review = stats.get("cargoReview")
    if not review:
        return None
    groups = (
        (review.get("alias", {}).get("tonQty"), "theo mã ngoài danh mục"),
        (review.get("inferred", {}).get("tonQty"), "phân loại theo mô tả hoặc dịch vụ"),
        (current.get("", {}).get("total"), "chưa xác định mặt hàng"),
    )
    parts = []
    for tons, label in groups:
        if tons:
            amount = f"{tons:,.3f}".translate(str.maketrans(".,", ",."))
            parts.append(f"{amount} tấn {label}")
    if parts:
        return f"Trong tổng tháng {month:02d} có " + ", ".join(parts) + "."


def _quantity_sheet(book, report, mode, month, periods):
    sheet = _sheet(book, f"SL {month:02d}", "SẢN LƯỢNG DỊCH VỤ THEO MẶT HÀNG TRÊN HÓA ĐƠN",
                   report, mode, month, "Đơn vị tính tấn dịch vụ")
    _write(sheet, 4, 2, "MẶT HÀNG", height=2, style="header")
    for start, title in [(3, f"THÁNG {month:02d}"), (6, f"LŨY KẾ ĐẾN THÁNG {month:02d}")]:
        _write(sheet, 4, start, title, span=3, style="header")
        for i, label in enumerate(["Cửa Lò", "Bến Thủy", "Cộng"]):
            _write(sheet, 5, start + i, label, style="header")
    for start, title in [(9, "KHÁC VÀ CHƯA PHÂN BỔ (TẤN)"), (11, "SỐ DÒNG THIẾU LƯỢNG")]:
        _write(sheet, 4, start, title, span=2, style="header")
        _write(sheet, 5, start, f"Tháng {month:02d}", style="header")
        _write(sheet, 5, start + 1, "Lũy kế", style="header")
    current, cumulative = _quantities(periods[-1:]), _quantities(periods)
    current_total = _totals(current)
    _quantity_row(sheet, 6, "I", "Tổng tấn dịch vụ có số lượng",
                  current_total, _totals(cumulative), total=True)
    for number, name in enumerate(sorted(cumulative, key=lambda n: (not n, n.casefold())), 1):
        _quantity_row(sheet, 6 + number, number, name or "Chưa xác định mặt hàng",
                      current.get(name, {}), cumulative[name])
    _note(sheet, 7 + len(cumulative), "Một lô hàng có thể phát sinh nhiều dịch vụ. Không dùng tổng tấn dịch vụ làm sản lượng thông qua.")
    _note(sheet, 8 + len(cumulative), "Cột Cộng đã gồm phần khác và chưa phân bổ. Chỉ cộng các dòng có đơn vị tấn và có số lượng.")
    _note(sheet, 9 + len(cumulative), "Ô trống biểu thị chưa có số liệu. Số 0 biểu thị giá trị đã ghi nhận hoặc tổng bằng 0.")
    alerts = []
    if current_total.get("missing"):
        alerts.append(f"{current_total['missing']} dòng thiếu số lượng chưa tính vào tổng tấn.")
    if periods[-1].get("repeatTons"):
        alerts.append(f"{periods[-1]['repeatTons']} chứng từ lặp số tấn giữa các dịch vụ. Báo cáo giữ nguyên từng dòng.")
    if alerts:
        _note(sheet, 10 + len(cumulative), f"Trong tháng {month:02d}, " + " ".join(alerts), attention=True)
    note = _cargo_note(periods[-1], month, current)
    if note:
        _note(sheet, sheet.max_row + 1, note)


def _goods_parts(period):
    """A split replaces the source total, including any lines still awaiting review."""
    splits = period.get("goods_splits", {})
    for name, item in period["audit"]["goods"].items():
        if name not in splits:
            yield (*classify_goods(name), name), item
            continue
        for part in splits[name]:
            yield (part["group"], part["type"], name), part


def _sales_by_goods(periods):
    """The same Bravo name can belong to different paths, even in one month."""
    sources = defaultdict(dict)
    for period in periods:
        for path, item in _goods_parts(period):
            amounts = sources[path]
            for key in ("lines", "net", "vat"):
                amounts[key] = amounts.get(key, 0) + item[key]
            if item["tonQty"] is not None:
                amounts["tons"] = amounts.get("tons", 0) + Decimal(str(item["tonQty"]))

    groups = {group: {kind: {} for kind in TEMPLATE_TYPES.get(group, ())} for group in PRIMARY_GROUPS}
    for group, kind, name in sorted(sources, key=lambda p: (row_sort_key(*p[:2]), p[2].casefold(), p[2])):
        groups.setdefault(group, {}).setdefault(kind, {})[name] = sources[group, kind, name]
    return groups, _totals(sources)


def _sales_row(sheet, row, labels, amounts, level):
    style = ("header", "total", "detail")[level]
    dim = sheet.row_dimensions[row]
    dim.outlineLevel = level
    dim.hidden = level == 2
    dim.collapsed = level == 1 and bool(amounts)
    dim.height = 20 * max(len(wrap(text or "", width=w)) for text, w in zip(labels, (22, 23, 28)))
    for col, text in enumerate(labels, 1):
        _write(sheet, row, col, text, align="left", style=style)
    net, vat = amounts.get("net"), amounts.get("vat")
    gross = net + vat if amounts else None
    for col, value in enumerate((amounts.get("lines"), net, vat, gross, amounts.get("tons")), 4):
        _write(sheet, row, col, value, align="right", fmt=NUMBER if col == 8 else "#,##0", style=style)


def _goods_sheet(book, report, mode, month, periods, quarter=None):
    sheet = _base_sheet(book, "DT mặt hàng", [30, 31, 36, 12, 23, 22, 23, 19])
    sheet.sheet_properties.outlinePr.summaryBelow = False
    _write(sheet, 1, 3, "DOANH THU THEO NHÓM HÀNG VÀ LOẠI HÀNG", span=6, style="title")
    period = f"THÁNG {month:02d}" if month else f"LŨY KẾ ĐẾN THÁNG {report['months'][-1]['month']:02d}"
    if quarter:
        first = 3 * quarter - 2
        last = first + len(periods) - 1
        period = f"QUÝ {quarter} · THÁNG {first:02d} – {last:02d}"
        stamp = datetime.strptime(report["asOf"], TIME_FORMAT)
        if (stamp.year, stamp.month) == (report["year"], last):
            period += " (TẠM TÍNH)"
    _write(sheet, 2, 3, f"{period} NĂM {report['year']}", span=6, style="title")
    _write(sheet, 3, 1, f"Bravo. {MODES[mode]}. Cập nhật lúc {report['asOf']}. "
           "Số liệu gốc chưa gồm điều chỉnh trên dashboard.", span=6, style="note", align="left")
    _write(sheet, 3, 7, "Số tiền tính bằng đồng", span=2, style="note", align="right")
    note = "Ô trống là chưa có dữ liệu. Mở dấu + để xem chi tiết. Chỉ cộng một cấp để tránh tính trùng."
    splits = [period.get("goods_splits", {}) for period in periods]
    named = sum(part["lines"] for split in splits for source, parts in split.items() if source
                for part in parts if part["group"] in PRIMARY_GROUPS)
    confirmed = sum(part["lines"] for split in splits for part in split.get("", ()) if part["group"] != MISSING)
    if named:
        note += f" Đã bổ sung quy cách cho {named} dòng. Một tên Bravo có thể thuộc nhiều nhóm."
    if confirmed:
        note += (f" Nhân viên đã phân loại {confirmed} dòng trống tên trên Bravo. "
                 "Các trang SL giữ nguyên phân loại gốc.")
    sheet.row_dimensions[4].height = 20 * len(wrap(note, width=115))
    _write(sheet, 4, 1, note, span=8, style="note", align="left")
    for col, label in enumerate(("Nhóm hàng", "Loại hàng", "Tên trên Bravo", "Số dòng", "Trước VAT",
                                 "VAT", "Sau VAT", "Tấn dịch vụ"), 1):
        _write(sheet, 5, col, label, style="header")
    groups, total = _sales_by_goods(periods)
    _sales_row(sheet, 6, ("TỔNG CỘNG", None, None), total or {"lines": 0, "net": 0, "vat": 0}, 0)
    row = 7
    for group, kinds in groups.items():
        subtotals = {kind: _totals(names) for kind, names in kinds.items()}
        _sales_row(sheet, row, (group, None, None), _totals(subtotals), 0)
        row += 1
        for kind, names in kinds.items():
            _sales_row(sheet, row, (None, kind, None), subtotals[kind], 1)
            row += 1
            for source, amounts in names.items():
                label = source or (MISSING if group == MISSING else BLANK_SOURCE)
                _sales_row(sheet, row, (group, kind, label), amounts, 2)
                row += 1
    _write(sheet, row, 1, "Chỉ cộng số tấn dịch vụ đã ghi nhận. Một lô hàng có thể phát sinh nhiều dịch vụ. "
           "Không dùng tổng này làm sản lượng thông qua.", span=8, style="note", align="left")
    sheet.row_dimensions[row].height = 26


def quarter_available(report, quarter):
    stamp = datetime.strptime(report["asOf"], TIME_FORMAT)
    last = min(quarter * 3, stamp.month) if stamp.year == report["year"] else quarter * 3
    return (stamp.year >= report["year"] and last >= quarter * 3 - 2
            and [m["month"] for m in report["months"] if quarter * 3 - 2 <= m["month"] <= quarter * 3]
            == list(range(quarter * 3 - 2, last + 1)))


def export_report(report, mode, month, *, quarter=None) -> bytes:
    """Produce a fixed, formula-free snapshot. Month 0 includes all monthly tabs."""
    if mode not in MODES or type(month) is not int or not 0 <= month <= 12:
        raise ValueError("Bộ lọc báo cáo không hợp lệ.")
    if quarter is not None and (type(quarter) is not int or not 1 <= quarter <= 4 or month
                                or not quarter_available(report, quarter)):
        raise ValueError("Kỳ báo cáo không hợp lệ.")
    first = 3 * quarter - 2 if quarter else month or 1
    last = 3 * quarter if quarter else month or 12
    # Monthly sheets retain year-to-date figures, while the goods sheet is scoped to the selection.
    selected = [row for row in report["months"] if row["month"] <= last]
    if not selected or selected[-1]["month"] < first:
        raise ValueError("Chưa có dữ liệu tháng yêu cầu.")
    book = Workbook()
    book.remove(book.active)
    periods = []
    for row in selected:
        periods.append(row[mode])
        if row["month"] >= first:
            _revenue_sheet(book, report, mode, row["month"], periods)
            _quantity_sheet(book, report, mode, row["month"], periods)
    _goods_sheet(book, report, mode, month, [row[mode] for row in selected if row["month"] >= first], quarter)
    output = BytesIO()
    book.save(output)
    return output.getvalue()
