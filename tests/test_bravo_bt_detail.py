"""Synthetic values mirroring only header variations of the 2026 template."""
from contextlib import nullcontext
from types import SimpleNamespace
import sys

import pytest

from scripts.bravo_revenue.bt_detail import read_bt


class Sheet:
    nrows = 7

    def __init__(self, name, header, subheader, data, total, tax):
        self.name = name
        self.ncols = len(header)
        self.rows = [dict(enumerate(header)), subheader, data, {}, total, tax, {}]

    def cell_value(self, r, c):
        return self.rows[r].get(c, "")

    def cell(self, row, col):
        v = self.cell_value(row, col)
        return SimpleNamespace(value=v, ctype=0 if v == "" else 1 if isinstance(v, str) else 2)

    def col_slice(self, col, start, end):
        for row in range(start, end):
            yield self.cell(row, col)


@pytest.fixture
def book(monkeypatch):
    sheets = {}
    for m in range(1, 11):
        name = f"T{m:02}.2026"
        sheets[name] = Sheet(
            name, ["TT", "Số", "Nơi", "Tên tàu", "Tấn", "Tấn", "Tổng cộng", "Bốc xếp",
                   "Kho bãi (10%)", "DV khác", "", "BT", "VP"],
            {1: "HĐ", 2: "XHĐ", 4: "TQ", 5: "BX", 9: "Phí xe C/H", 10: "Đổ rác"},
            {0: 1, 1: "0001", 4: 0, 5: 1.25, 6: 217.46, 7: 108, 8: 110, 9: -0.54, 11: 108, 12: 110},
            {3: "Tổng cộng", 6: 217.46, 7: 108, 8: 110, 9: -0.54},
            {7: 8, 8: 10, 9: -0.04},
        )
        name = f"Thu khac T{m:02}-2026"
        sheets[name] = Sheet(
            name, ["TT", "Nội dung", "Ngày", "Vị", "Tổng cộng", "Tiền nhà", "Hàng thông qua",
                   "Phụ thu DV khác", "Nâng hạ cont", "Điện sáng internet", "Tiền nước", "Phí gỗ dăm", ""],
            {4: "VNĐ"}, {0: 1, 1: "PRIVATE", 4: 108, 6: 108, 12: 33},
            {1: "Cộng", 4: 108, 6: 108}, {6: 8},
        )
    fake = SimpleNamespace(sheet_names=sheets.keys, sheet_by_name=sheets.__getitem__)
    xlrd = SimpleNamespace(open_workbook=lambda *a, **kw: nullcontext(fake), XL_CELL_EMPTY=0,
                           XL_CELL_BLANK=6, XL_CELL_NUMBER=2, colname=str)
    monkeypatch.setitem(sys.modules, "xlrd", xlrd)
    return sheets


def test_splits_services_and_keeps_blanks_signs_and_equal_amounts(book):
    rows = read_bt("sample", 2026)
    assert len(rows) == 20
    assert "PRIVATE" not in str(rows)
    main, other = rows[:2]
    assert (main["row"], main["kind"], main["invoice"]) == (3, "main", "0001")
    assert (main["gross"], main["net"], main["vat"]) == (217460, 199500, 17960)
    assert main["tons"] == 0 and main["handling"] == 1.25
    assert main["items"]["002"] == main["items"]["003"] == 100000
    assert main["items"]["012"] == -500
    assert main["itemsGross"]["012"] == -540
    assert main["items"]["010"] is None and not main["warnings"]
    assert other["kind"] == "other" and other["invoice"] is None and other["tons"] is None
    assert other["items"]["012"] == 100000 and not other["warnings"]


def test_unlabelled_invoice_absent_and_volume_only_rows_retained(book):
    book["T01.2026"] = Sheet(
        "T01.2026", ["TT", "Tên tàu", "Tấn BX", "Tấn TQ", "Tổng cộng", "Bốc xếp", "BT"],
        {1: "PRIVATE", 2: 4, 3: 3, 4: 0}, {4: 0}, {1: "Tổng cộng"}, {},
    )
    rows = read_bt("sample", 2026)
    assert len(rows) == 20
    assert rows[0]["invoice"] is None
    assert (rows[0]["tons"], rows[0]["handling"]) == (3, 4)
    assert rows[0]["gross"] == 0 and rows[0]["net"] is None and rows[0]["warnings"]


def test_does_not_force_source_total_or_vat_to_match(book):
    book["T01.2026"].rows[2][6] = 215
    book["T01.2026"].rows[5][8] = 9
    first = read_bt("sample", 2026)[0]
    assert first["gross"] == 215000 and first["net"] is None and first["vat"] is None
    assert first["items"]["003"] is None and first["itemsGross"]["003"] == 110000
    assert len(first["warnings"]) == 2


def test_rejects_unknown_layout_duplicate_tabs_or_wrong_year(book):
    with pytest.raises(ValueError, match="2026"):
        read_bt("sample", 2027)
    book["T01-2026"] = book["T01.2026"]
    with pytest.raises(ValueError, match="một trang"):
        read_bt("sample", 2026)
    del book["T01-2026"]
    book["T03.2026"].rows[0][8] = "Mới"
    with pytest.raises(ValueError, match="dịch vụ"):
        read_bt("sample", 2026)
