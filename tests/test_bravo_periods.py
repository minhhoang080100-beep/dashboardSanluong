"""Synthetic extensions of the 2026 monthly templates, without actual customer records."""
from copy import deepcopy

import pytest

from scripts.bravo_revenue.bt_detail import read_bt
from scripts.bravo_revenue.cl_detail import read_cl
from scripts.bravo_revenue.diagnostics import read_diagnostics
from test_bravo_bt_detail import book as bt_book
from test_bravo_cl_detail import sheets as cl_book
from test_bravo_diagnostics import sheets as monthly_books


@pytest.mark.parametrize("month", [0, 13, 2.0, True, "11", None])
def test_period_validated_before_opening_any_file(month):
    for reader, paths in [(read_cl, ["cl"]), (read_bt, ["bt"]), (read_diagnostics, ["cl", "bt", "sl"])]:
        with pytest.raises(ValueError, match="1 đến 12"):
            reader(*paths, 2026, last_month=month)


def _add(book, original, name):
    sheet = deepcopy(book[original])
    sheet.name = name
    book[name] = sheet
    return sheet


def test_cl_reads_only_requested_months_and_refuses_stale_other_tab(cl_book):
    assert len(read_cl("cl", 2026, last_month=1)) == 7
    with pytest.raises(ValueError, match="tháng 11"):
        read_cl("cl", 2026, last_month=11)
    for m in [11, 12]:
        for prefix in ["T", "C5.T", "Thu khác T"]:
            old = f"{prefix}10" + ("-2026" if prefix.startswith("Thu") else ".2026")
            sheet = _add(cl_book, old, f"{prefix}{m}.2026")
            sheet[1, 0] = f"Tháng {m} năm 2026"
    assert len(read_cl("cl", 2026, include_office=True, last_month=12)) == 96
    cl_book["Thu khác T11.2026"][1, 0] = "Tháng 12 năm 2026"
    with pytest.raises(ValueError, match="11/2026"):
        read_cl("cl", 2026, last_month=11)


def test_bt_rejects_ambiguous_and_old_tabs(bt_book):
    assert len(read_bt("bt", 2026, last_month=3)) == 6
    for m in [11, 12]:
        for old in ["T10.2026", "Thu khac T10-2026"]:
            sheet = _add(bt_book, old, old.replace("10", str(m)))
            sheet.rows.insert(0, {0: f"Tháng {m} năm 2026"})
            sheet.nrows += 1
    assert len(read_bt("bt", 2026, last_month=12)) == 24
    bt_book["T12.2025"] = bt_book.pop("T12.2026")
    with pytest.raises(ValueError, match="tháng 12"):
        read_bt("bt", 2026, last_month=12)
    bt_book["T11-2026"] = bt_book["T11.2026"]
    with pytest.raises(ValueError, match="tháng 11"):
        read_bt("bt", 2026, last_month=11)


def test_full_year_requires_current_headings_and_teu_coverage(monthly_books):
    cl, bt, sl = monthly_books
    assert len(read_diagnostics("cl", "bt", "sl", 2026, last_month=1)) == 1
    for m in [11, 12]:
        for book, old, new, title in [(cl, "T10-2026", f"T{m}-2026", 1),
                                      (bt, "T10.2026", f"T{m}.2026", 1),
                                      (cl, "C5.T10.2025", f"C5.T{m}.2026", 1),
                                      (sl, "SL T10 ", f"SL {m}", 2)]:
            _add(book, old, new).cells[title, 0] = f"Tháng {m} năm 2026"
        sl["Cont - Teu"].cells[m + 1, 0] = f"Tháng {m}"
        sl["Cont - Teu"].cells[m + 1, 3] = m * 10
    checks = read_diagnostics("cl", "bt", "sl", 2026, last_month=12)
    assert checks[-1]["teu"] == 120 and not checks[-1]["warnings"]
    assert checks[:10] == read_diagnostics("cl", "bt", "sl", 2026)
    sl["SL 12"].cells[2, 0] = "Tháng 12 năm 2025"
    with pytest.raises(ValueError, match="12/2026"):
        read_diagnostics("cl", "bt", "sl", 2026, last_month=12)
    sl["Cont - Teu"].nrows = 12
    with pytest.raises(ValueError, match="Cont - Teu"):
        read_diagnostics("cl", "bt", "sl", 2026, last_month=11)
