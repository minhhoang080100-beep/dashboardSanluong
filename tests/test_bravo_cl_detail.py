"""Synthetic, in-memory Cửa Lò sheets. No company workbook or Excel required."""
from contextlib import nullcontext
import sys
from types import SimpleNamespace

import pytest

from scripts.bravo_revenue.cl_detail import read_cl


class Sheet(dict):
    nrows, ncols = 16, 15

    def cell(self, row, col):
        v = self.get((row, col), "")
        if isinstance(v, SimpleNamespace):
            return v
        return SimpleNamespace(value=v, ctype=0 if v == "" else 1 if isinstance(v, str) else 2)

    def cell_value(self, row, col):
        return self.cell(row, col).value

    def col_slice(self, col, start, end):
        return [self.cell(r, col) for r in range(start, end)]


@pytest.fixture
def sheets(monkeypatch):
    book = {}
    for m in range(1, 11):
        for prefix in ("T", "C5.T"):
            c5 = prefix == "C5.T"
            g = 10 if m < 8 else 9
            s = Sheet({
                (1, 0): f"Tháng {m} năm 2026", (4, 6 if c5 else 5): "TQ", (4, 7): "BX",
                (3, g): "T.Cộng", (4, g): "VNĐ", (3, g + 1): "Thuê nhân công" if c5 else "Bốc xếp",
                (4, g + 1): "Có thuế", (4, g + 2): "Ko thuế", (3, g + 3): "Nước", (4, g + 3): "Có thuế",
                (5, g): 13.85, (5, g + 1): 10.8, (5, g + 2): 2, (5, g + 3): 1.05,
                (6, g): -1.08, (6, g + 1): -1.08, (7, g): 0, (7, g + 1): 0,
                (8, 3): "Tổng cộng", (8, g + 1): 9.72, (8, g + 2): 2, (8, g + 3): 1.05,
                (10, g + 1): 9, (10, g + 2): 2, (10, g + 3): 1,
            })
            if c5:
                s.update({(3, 1): "Số", (4, 1): "HĐ", (5, 1): "0001", (6, 1): 2.0})
            else:
                s.update({(5, 4): 1.5, (5, 5): 1.5, (5, 6): 2.5, (5, 7): 2.5, (5, 1): "private"})
            s.name = f"{prefix}{m}.2026"
            book[s.name] = s
        t = Sheet({
            (4, 1): "Nội dung", (4, 4): "Tổng cộng", (4, 5): "Phụ thu DV khác", (4, 6): "Phí gỗ dăm",
            (5, 1): "Văn phòng", (6, 4): 11, (6, 5): 11,
            (7, 1): "Cộng", (7, 5): 11, (9, 5): 10,
            (10, 1): "Cửa Lò", (11, 4): 10.8, (11, 5): 10.8,
            (12, 1): "Cộng", (12, 5): 10.8, (14, 5): 10, (15, 1): "Tổng cộng", (15, 4): 21.8,
        })
        t.name = "Thu khác T03-2025" if m == 3 else f"Thu khác T{m}-2026"
        book[t.name] = t
    stub = SimpleNamespace(sheet_names=book.keys, sheet_by_name=book.__getitem__)
    monkeypatch.setitem(sys.modules, "xlrd", SimpleNamespace(
        XL_CELL_EMPTY=0, XL_CELL_BLANK=6, XL_CELL_NUMBER=2, colname=str,
        open_workbook=lambda path, on_demand: nullcontext(stub)))
    return book


def test_read_cl_keeps_original_columns_and_unique_cells(sheets):
    rows = read_cl("file", 2026, include_office=True)
    assert len(rows) == len({(r["sheet"], r["row"]) for r in rows}) == 80
    assert len(read_cl("file", 2026)) == 70
    assert "private" not in str(rows)
    for month in (1, 8, 10):
        cl, credit, zero, c5, second, blank, vp, other = [r for r in rows if r["month"] == month]
        assert (cl["row"], cl["gross"], cl["net"], cl["vat"]) == (6, 13850, 13000, 850)
        assert cl["items"]["002"] == 12000 and cl["itemsGross"]["002"] == 12800
        assert cl["items"]["010"] == 1000 and cl["items"]["001"] is None
        assert cl["serviceColumns"] == 3 and credit["serviceColumns"] == 1
        assert cl["tons"] == 1.5 and cl["handling"] == 2.5
        assert credit["net"] == -1000 and credit["vat"] == -80 and zero["net"] == 0
        assert c5["invoice"] == "0001" and second["invoice"] == "2" and blank["invoice"] is None
        assert c5["items"]["001"] == 12000 and c5["tons"] is None
        assert vp["items"]["008"] == other["items"]["012"] == 10000
        assert vp["vat"] == 1000 and other["vat"] == 800 and other["kind"] == "other"


def test_cl_preserves_error_and_unallocated_lines(sheets):
    sheets["T1.2026"][5, 10] = SimpleNamespace(value=23, ctype=5)
    sheets["T1.2026"][7, 10] = 20
    sheets["Thu khác T1-2026"][11, 5] = ""
    sheets["Thu khác T1-2026"][11, 6] = 10.8
    main, _, missing, *_, other = [r for r in read_cl("file", 2026) if r["month"] == 1]
    assert main["gross"] is main["net"] is None and main["warnings"]
    assert missing["gross"] == 20000 and missing["net"] is missing["vat"] is None
    assert other["itemsGross"]["?"] == 10800 and other["net"] is None and other["warnings"]


def test_cl_rejects_ambiguous_or_changed_templates(sheets):
    with pytest.raises(ValueError, match="2026"):
        read_cl("file", 2025)
    sheets["T01-2026"] = sheets["T1.2026"]
    with pytest.raises(ValueError, match="duy nhất"):
        read_cl("file", 2026)
    del sheets["T01-2026"]
    sheets["T1.2026"][3, 11] = "Mục mới"
    with pytest.raises(ValueError, match="cột dịch vụ"):
        read_cl("file", 2026)
