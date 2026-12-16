"""Validate the revenue reader with synthetic cells, without company workbooks."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts.bravo_revenue import reference


@pytest.fixture
def cells():
    values = {
        "C2": "THÁNG 03 - NĂM 2030", "K3": "Đơn vị tính: 1.000vn®",
        "C5": "V.PHÒNG", "D5": "XN CỬA LÒ", "E5": "BẾN SỐ 5", "F5": "XN B.THỦY",
        "B6": "TỔNG DOANH THU", "B7": "TRONG ĐÓ THUẾ VAT", "B8": "TỔNG DOANH THU ĐÃ TRỪ THUẾ VAT",
        "B24": "TỔNG SẢN LƯỢNG TQ", "B25": "TỔNG SẢN LƯỢNG BỐC XẾP",
        "G6": 16.875, "G7": 1.125, "G8": 15.75, "G24": 19, "G25": 21,
        "C8": 0, "D8": 14.125, "E8": 1.625, "F8": 0,
        "C9": 0, "D10": 14.125, "E9": 1.625,
    }
    for code, row in reference.ITEM_ROWS.items():
        values[f"A{row}"] = code
        values[f"G{row}"] = values.get(f"D{row}", 0) + values.get(f"E{row}", 0)
    return values


def test_reference_reads_only_available_cached_months(monkeypatch, cells):
    sheet = MagicMock(title="T03.2030")
    sheet.iter_rows.return_value = [[SimpleNamespace(coordinate=k, value=v) for k, v in cells.items()]]
    cached, source = MagicMock(), MagicMock()
    cached.worksheets = [sheet, MagicMock(title="T01.2029")]
    loader = MagicMock(side_effect=[cached, source])
    monkeypatch.setattr(reference, "load_workbook", loader)
    ref = reference.load_reference(Path("example.xlsx"), 2030)
    assert list(ref) == [3]
    assert ref[3]["matrix"]["001"] == {"vp": 0, "cl": None, "c5": 1625, "bt": None}
    assert ref[3]["net"] == 15750 and ref[3]["gross"] == 16875
    assert ref[3]["throughput"] == 19 and ref[3]["handling"] == 21
    assert all(call.kwargs["read_only"] and not call.kwargs["keep_links"] for call in loader.call_args_list)
    assert loader.call_args_list[0].kwargs["data_only"]
    cached.close.assert_called_once()
    source.close.assert_called_once()


def test_missing_cached_formula_is_not_a_blank(monkeypatch):
    sheet = MagicMock(title="T03.2030")
    cached, source = MagicMock(), MagicMock()
    cached.worksheets = [sheet]
    source["T03.2030"].iter_rows.return_value = [[SimpleNamespace(data_type="f", row=9, coordinate="E9")]]
    monkeypatch.setattr(reference, "load_workbook", MagicMock(side_effect=[cached, source]))
    with pytest.raises(ValueError, match="E9"):
        reference.load_reference(Path("example.xlsx"), 2030)


@pytest.mark.parametrize("cell,value", [
    ("K3", "Đơn vị tính: đồng"), ("C2", "THÁNG 03 - NĂM 2029"),
    ("A10", "001"), ("D5", "XN B.THỦY"), ("G6", 17), ("D10", 0),
    ("G8", None), ("C9", False), ("G24", 1.2), ("G25", "#REF!"),
])
def test_rejects_wrong_template_or_totals(cells, cell, value):
    cells[cell] = value
    with pytest.raises(ValueError):
        reference._parse_month("T03.2030", 3, 2030, cells)
