"""Read the monthly BM.KHKD.07.02a reference without recalculating or saving it."""

import re
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import TypedDict
from unicodedata import normalize

from openpyxl import load_workbook


class MonthReference(TypedDict):
    net: int
    vat: int
    gross: int
    items: dict[str, int]
    units: dict[str, int]
    matrix: dict[str, dict[str, int | None]]
    throughput: int
    handling: int
    sheet: str


# Rows 16–18 and 20–21 are already included in their parent categories.
ITEM_ROWS = {
    "001": 9, "002": 10, "003": 11, "004": 12, "005": 13,
    "007": 14, "008": 15, "009": 19, "010": 22, "012": 23,
}
UNITS = {"vp": "C", "cl": "D", "c5": "E", "bt": "F"}


def _text(value: object) -> str:
    return " ".join(normalize("NFC", str(value)).upper().split())


def _parse_month(sheet: str, month: int, year: int, cells: dict[str, object]) -> MonthReference:
    def require(condition: bool, location: str) -> None:
        if not condition:
            raise ValueError(f"{sheet}!{location}: kiểm tra mẫu, giá trị và công thức đã lưu.")

    def number(address: str, scale: int = 1000) -> int:
        value = cells.get(address)
        require(type(value) in (float, int), address)
        amount = Decimal(str(value)) * scale
        # Ignore Excel floating-point residue, never truncate a genuine fraction.
        require(amount.is_finite() and abs(amount - amount.to_integral_value()) < Decimal("0.0001"), address)
        return int(amount.to_integral_value())

    period = re.compile(rf"THÁNG 0?{month}\s*-\s*NĂM {year}")
    require(any(period.fullmatch(_text(cells.get(k))) for k in ("C2", "F2")), "C2:F2")
    # The legacy March heading uses TCVN3 ® for đ.
    require(_text(cells.get("K3")).replace(" ", "") in {"ĐƠNVỊTÍNH:1.000VNĐ", "ĐƠNVỊTÍNH:1.000VN®"}, "K3")
    require([_text(cells.get(c + "5")) for c in UNITS.values()] ==
            ["V.PHÒNG", "XN CỬA LÒ", "BẾN SỐ 5", "XN B.THỦY"], "C5:F5")
    for key, label in (("B6", "TỔNG DOANH THU"), ("B7", "TRONG ĐÓ THUẾ VAT"),
                       ("B8", "TỔNG DOANH THU ĐÃ TRỪ THUẾ VAT"),
                       ("B24", "TỔNG SẢN LƯỢNG TQ"), ("B25", "TỔNG SẢN LƯỢNG BỐC XẾP")):
        require(_text(cells.get(key)).startswith(label), key)

    gross, vat, net = (number(k) for k in ("G6", "G7", "G8"))
    require(gross == net + vat, "G6:G8")
    units = {unit: number(c + "8") for unit, c in UNITS.items()}
    items = {}
    matrix = {}
    for code, row in ITEM_ROWS.items():
        require(_text(cells.get(f"A{row}")) == code, f"A{row}")
        items[code] = number(f"G{row}")
        matrix[code] = {
            unit: None if cells.get(f"{c}{row}") is None else number(f"{c}{row}")
            for unit, c in UNITS.items()
        }
        require(sum(x for x in matrix[code].values() if x is not None) == items[code], f"C{row}:G{row}")
    for unit, column in UNITS.items():
        require(sum(r[unit] for r in matrix.values() if r[unit] is not None) == units[unit], column + "8")
    require(sum(items.values()) == sum(units.values()) == net, "G8")
    return MonthReference(net=net, vat=vat, gross=gross, items=items, units=units, matrix=matrix,
                          throughput=number("G24", 1), handling=number("G25", 1), sheet=sheet)


def load_reference(path: Path, year: int) -> dict[int, MonthReference]:
    """Read available Tmm.yyyy sheets, returning đồng and tonnes. Never fill missing months."""
    if type(year) is not int or not 1000 <= year <= 9999:
        raise ValueError("Năm báo cáo không hợp lệ.")
    result = {}
    with closing(load_workbook(path, read_only=True, data_only=True, keep_links=False)) as cached, \
         closing(load_workbook(path, read_only=True, data_only=False, keep_links=False)) as source:
        for ws in cached.worksheets:
            match = re.fullmatch(rf"T(\d{{1,2}})\.{year}", ws.title, flags=re.IGNORECASE)
            if not match:
                continue
            month = int(match[1])
            if not 1 <= month <= 12 or month in result:
                raise ValueError(f"{ws.title}: tháng không hợp lệ hoặc bị trùng.")
            cells = {cell.coordinate: cell.value for row in ws.iter_rows(max_row=25, max_col=12)
                     for cell in row if cell.value is not None}
            # A missing cached formula in the matrix must not look like an unused category.
            for row in source[ws.title].iter_rows(min_row=9, max_row=23, min_col=3, max_col=6):
                for cell in row:
                    if cell.data_type == "f" and cell.row in ITEM_ROWS.values() and cell.coordinate not in cells:
                        raise ValueError(f"{ws.title}!{cell.coordinate}: thiếu kết quả công thức đã lưu.")
            result[month] = _parse_month(ws.title, month, year, cells)
    if not result:
        raise ValueError(f"Không tìm thấy bảng doanh thu tháng cho năm {year}.")
    return dict(sorted(result.items()))
