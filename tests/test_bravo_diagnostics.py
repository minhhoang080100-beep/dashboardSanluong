"""Synthetic XLS values only. No invoices, external database or Excel required."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
import sys

import pytest

from scripts.bravo_revenue.diagnostics import read_diagnostics


class Sheet:
    nrows, ncols = 16, 12

    def __init__(self, name):
        self.name = name
        self.cells = {}

    def cell_value(self, r, c):
        return self.cells.get((r, c), "")

    def col_slice(self, col, start, end):
        for row in range(start, end):
            value = self.cell_value(row, col)
            yield SimpleNamespace(value=value, ctype=0 if value == "" else 1 if isinstance(value, str) else 2)


class Book(dict):
    sheet_names = dict.keys
    sheet_by_name = dict.__getitem__

    def add(self, name):
        self[name] = Sheet(name)
        return self[name].cells


@pytest.fixture
def sheets():
    cl, bt, sl = Book(), Book(), Book()
    teu = sl.add("Cont - Teu")
    teu[1, 3] = "Tổng"
    for m in range(1, 11):
        teu[m + 1, 0] = f"Tháng {m}"
        teu[m + 1, 3] = m * 10
        title = f"Tháng {m} năm 2026"
        report = sl.add(f"SL T{m:02} ")
        report.update({(2, 0): title, (4, 2): "Cửa Lò", (4, 3): "Bến Thủy", (5, 1): "Sản lượng hàng thông qua",
                       (5, 2): 10.0, (5, 3): 0, (5, 4): 10, (6, 1): "Hàng xuất khẩu", (6, 2): 3,
                       (7, 1): "Container", (7, 2): 3, (7, 4): 3, (8, 1): "Hàng nội địa", (8, 2): 7,
                       (9, 1): "Xuất nội", (9, 2): 7, (10, 1): "Cát", (10, 2): 7, (10, 3): 0, (10, 4): 7,
                       (11, 0): "II", (11, 1): "TỔNG SẢN LƯỢNG XẾP DỠ", (11, 2): 55, (12, 1): "Khác"})
        main = cl.add("T03.2025" if m == 3 else f"T{m}-2026")
        main.update({(1, 0): title, (3, 4): "Tấn", (4, 4): "TQ", (5, 4): 10.25, (5, 5): 10.25,
                     (6, 1): "Tổng cộng", (6, 4): 10.25, (6, 5): 10.25})
        other = bt.add(f"T{m:02}.2026")
        other.update({(1, 0): title, (3, 6): "TẤN TQ", (4, 6): 0.0, (6, 3): "Tổng cộng", (6, 6): 0})
        c5 = cl.add("C5.T10.2025" if m == 10 else f"C5.T{m}.2026")
        c = 10 if m < 8 else 9
        c5.update({(1, 0): title, (3, c): "T. CỘNG", (4, c): "VNĐ", (5, c): 12.432, (6, c): 0,
                   (7, c): 12.432, (8, 3): "TỔNG CỘNG", (8, c): 24.864, (9, c): 2.4})
    stub = SimpleNamespace(XL_CELL_EMPTY=0, XL_CELL_BLANK=6, XL_CELL_NUMBER=2,
                           open_workbook=lambda path, on_demand: nullcontext({"cl": cl, "bt": bt, "sl": sl}[path]))
    with patch.dict(sys.modules, xlrd=stub):
        yield cl, bt, sl


def test_reads_only_detail_and_preserves_duplicate_amounts(sheets):
    checks = read_diagnostics("cl", "bt", "sl", 2026)
    assert len(checks) == 10
    assert all(m["c5Gross"] == [12432, 12432] for m in checks)
    assert all(m["clTons"] == 10.25 and m["btTons"] == 0 for m in checks)
    assert checks[2]["warnings"] and checks[-1]["warnings"]
    assert checks[-1]["teu"] == 100
    assert checks[-1]["c5Sheet"] == "C5.T10.2025"


def test_blank_not_zero_and_mismatched_title(sheets):
    _, bt, volume = sheets
    del bt["T01.2026"].cells[4, 6]
    del volume["SL T01 "].cells[5, 2]
    volume["SL T01 "].cells[2, 0] = "Tháng 5 năm 2025"
    first = read_diagnostics("cl", "bt", "sl", 2026)[0]
    assert first["btTons"] is None and first["reportCL"] is None
    assert first["reportBT"] == 0
    assert "5/2025" in first["warnings"][0]


def test_rejects_unverified_total_and_other_years(sheets):
    cl, _, _ = sheets
    cl["C5.T1.2026"].cells[8, 10] = 45
    with pytest.raises(ValueError, match="khớp tổng"):
        read_diagnostics("cl", "bt", "sl", 2026)
    with pytest.raises(ValueError, match="2026"):
        read_diagnostics("cl", "bt", "sl", 2027)


def test_only_leaf_rows_before_section_ii_preserve_missing_terminal(sheets):
    first = read_diagnostics("cl", "bt", "sl", 2026)[0]
    assert first["cargo"] == [
        {"flow": "Xuất khẩu", "name": "Container", "cl": 3, "bt": None, "total": 3},
        {"flow": "Xuất nội", "name": "Cát", "cl": 7, "bt": 0, "total": 7},
    ]
    assert not first["warnings"]


def test_inconsistent_and_missing_cargo_totals_are_not_rewritten(sheets):
    report = sheets[2]["SL T01 "].cells
    report[7, 4] = 8
    del report[10, 4]
    first = read_diagnostics("cl", "bt", "sl", 2026)[0]
    assert [item["total"] for item in first["cargo"]] == [8, None]
    assert any("dòng 8 lệch" in w for w in first["warnings"])
    assert any("dòng 11 thiếu" in w for w in first["warnings"])
    assert any("lệch tổng tấn toàn cảng" in w for w in first["warnings"])
