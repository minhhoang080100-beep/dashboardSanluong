"""Exercise the downloadable Bravo workbook without any external template."""
from copy import deepcopy
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
import pytest

from backend.business_export import export_report


def goods(tons, units, missing=0, *, net=0, vat=0, lines=1):
    return dict(net=net, vat=vat, lines=lines, tonQty=tons, tonByUnit=units, tonBreakdown={"unknownQty": missing})


def stats(codes, cargo):
    pairs = [pair for units in codes.values() for pair in units.values()]
    return {"net": sum(v for v, _ in pairs), "vat": sum(t for _, t in pairs),
            "byCode": codes, "audit": {"goods": cargo}}


@pytest.fixture
def report():
    first = stats({"002": {"cl": [1001, 80], "bt": [2707, 217], "c5": [1234, 99]},
                   "005": {"vp": [1000, 80]}, "?": {"other": [222, 18]}},
                  {"Đá": goods(12.345, {"cl": 10, "bt": 2.345}, net=4942, vat=396, lines=3),
                   "Than": goods(None, {}, missing=1, net=1000, vat=80), "Khác": goods(None, {}, net=222, vat=18),
                   "": goods(0, {"cl": 0})})
    second = stats({"002": {"bt": [-11, -1]}, "005": {"vp": [0, 123]}},
                   {"Đá": goods(2.124, {"bt": -1.1, "vp": 3, "other": .224}, missing=2, net=-11, vat=-1, lines=3),
                    "": goods(None, {}, missing=1, vat=123)})
    issued = stats({"005": {"cl": [3210, 256]}}, {"Gỗ": goods(1.5, {"cl": 1.5}, net=3210, vat=256)})
    return {"year": 2028, "asOf": "16:10 ngày 18/02/2028", "labels": {"002": "Bốc xếp", "005": "Cầu bến"},
            "months": [dict(month=1, posted=first, issued=issued),
                       dict(month=2, posted=second, issued=stats({}, {}))]}


def workbook(report, mode="posted", month=0):
    return load_workbook(BytesIO(export_report(report, mode, month)))


def dong(sheet, address):
    return Decimal(str(sheet[address].value)) * 1000


def cargo(sheet, name):
    return next([c.value for c in row[2:]] for row in sheet.iter_rows(min_row=7) if row[1].value == name)


def test_monthly_revenue_totals_retain_signs_and_all_accounts(report):
    before = deepcopy(report)
    book = workbook(report)
    assert report == before
    assert book.sheetnames == ["T01.2028", "SL 01", "T02.2028", "SL 02", "DT mặt hàng"]
    sheet = book["T01.2028"]
    assert sheet["A9"].value == "002"
    assert sheet["B9"].value == "Bốc xếp"
    assert sheet["C9"].value is None
    assert [dong(sheet, cell) for cell in ("D9", "F9", "G9")] == [2235, 2707, 4942]
    assert sheet["A11"].value == "?"
    assert dong(sheet, "E11") == 222
    assert dong(sheet, "G8") == 6164
    assert dong(sheet, "G7") == 494
    assert dong(sheet, "G6") == 6658
    assert dong(sheet, "L6") == dong(sheet, "G6")
    sheet = book["T02.2028"]
    assert dong(sheet, "G8") == -11
    assert dong(sheet, "G7") == 122
    assert dong(sheet, "G6") == 111
    assert dong(sheet, "C10") == 0
    assert sheet["G11"].value is None
    assert dong(sheet, "L8") == 6153
    assert dong(sheet, "L6") == 6769
    assert dong(sheet, "J11") == 222
    assert sheet["D9"].number_format == "#,##0.000"


def test_filtered_month_keeps_ytd_and_missing_tons_are_not_zeros(report):
    book = workbook(report, month=2)
    assert book.sheetnames == ["T02.2028", "SL 02", "DT mặt hàng"]
    assert dong(book["T02.2028"], "L8") == 6153
    sheet = book["SL 02"]
    assert "DỊCH VỤ" in sheet["C1"].value
    assert cargo(sheet, "Đá") == [None, -1.1, 2.124, 10, 1.245, 14.469, 3.224, 3.224, 2, 2]
    assert cargo(sheet, "Than") == [None] * 9 + [1]
    assert cargo(sheet, "Chưa xác định mặt hàng") == [None, None, None, 0, None, 0, None, None, 1, 1]
    assert sheet["E6"].value == 2.124 and sheet["H6"].value == 14.469
    assert sheet["K6"].value == 3 and sheet["L6"].value == 4
    assert "Khác" not in [c.value for c in sheet["B"]]


def test_issued_mode_uses_its_own_source_and_ignores_adjustments(report):
    report["adjustments"] = [{"net": 2500, "reference": "do-not-include"}]
    book = workbook(report, "issued")
    assert dong(book["T01.2028"], "G8") == 3210
    assert dong(book["T02.2028"], "G8") == 0
    assert dong(book["T02.2028"], "L8") == 3210
    assert book["SL 02"]["E6"].value is None
    assert book["SL 02"]["H6"].value == 1.5
    assert "đã phát hành" in book["SL 02"]["A3"].value
    assert all("do-not-include" not in str(c.value) for s in book for row in s for c in row)


def test_formula_like_names_and_older_records_are_safe(report):
    report["labels"]["002"] = "=1+2"
    report["months"][0]["posted"]["audit"]["goods"] = {
        "=1+2": dict(net=6164, vat=494, lines=1, tonQty=2), "#N/A": dict(net=0, vat=0, lines=1, tonQty=0),
        "@cargo": dict(net=0, vat=0, lines=1, tonQty=8)}
    book = workbook(report, month=1)
    assert book["T01.2028"]["B9"].value == "=1+2"
    assert cargo(book["SL 01"], "=1+2") == [None, None, 2, None, None, 2, 2, 2, None, None]
    assert {"=1+2", "#N/A", "@cargo"} <= {c.value for c in book["DT mặt hàng"]["C"]}
    for sheet in book:
        assert sheet.freeze_panes == "C6"
        assert sheet.page_setup.fitToWidth == 1
        assert all(c.data_type not in {"f", "e"} for row in sheet for c in row)


def test_goods_revenue_outline_reconciles_each_level_in_dong(report):
    report["months"][0]["posted"] = stats({"002": {"cl": [1300, 130]}}, {
        "Ngô rời": goods(11.5, {"cl": 11.5}, net=100, vat=8, lines=2),
        "DDGS": goods(10.625, {"cl": 10.625}, net=200, vat=16),
        "Than": goods(None, {}, net=800, vat=64),
        "Điện": goods(None, {}, net=100, vat=10),
        "Tên mới": goods(None, {}, net=100, vat=10),
        "": goods(0, {"cl": 0}, vat=22),
    })
    report["months"][1]["posted"] = stats({"002": {"bt": [-20, -2]}}, {
        "Ngô rời": goods(-.125, {"bt": -.125}, net=-20, vat=-2),
    })
    sheet = workbook(report)["DT mặt hàng"]
    assert sheet.sheet_properties.outlinePr.summaryBelow is False
    assert "LŨY KẾ ĐẾN THÁNG 02 NĂM 2028" in sheet["C2"].value
    assert [c.value for c in sheet[6][3:]] == [8, 1280, 128, 1408, 22]
    assert sheet["E6"].number_format == "#,##0"
    assert sheet["H6"].number_format == "#,##0.000"
    levels = [[], [], []]
    for i, row in enumerate(sheet.iter_rows(min_row=7, max_row=sheet.max_row - 1, values_only=True), 7):
        dim = sheet.row_dimensions[i]
        levels[dim.outlineLevel].append(row)
        assert dim.hidden == (dim.outlineLevel == 2)
        assert dim.collapsed == (dim.outlineLevel == 1 and row[3] is not None)
    for level in levels:
        assert [sum(row[k] or 0 for row in level) for k in range(3, 8)] == [8, 1280, 128, 1408, 22]
    groups = {r[0]: r[3:] for r in levels[0]}
    assert list(groups)[:5] == ["Hàng rời", "Hàng bao", "Hàng container", "Hàng sắt thép", "Hàng khác"]
    assert groups["Hàng rời"] == (5, 1080, 86, 1166, 22)
    assert groups["Hàng bao"] == (None,) * 5
    for kind in ("Đá trắng", "Quặng sắt", "Phân bón", "Cá ngừ"):
        assert next(row[3:] for row in levels[1] if row[1] == kind) == (None,) * 5
    assert groups["Dịch vụ và thu nhập khác"] == (1, 100, 10, 110, None)
    assert groups["Chờ xác nhận"] == (1, 100, 10, 110, None)
    assert groups["Chưa xác định mặt hàng"] == (1, 0, 22, 22, 0)
    assert next(r[3:] for r in levels[1] if r[1] == "Thức ăn gia súc") == (4, 280, 22, 302, 22)
    assert next(r for r in levels[2] if r[2] == "Ngô rời") == (
        "Hàng rời", "Thức ăn gia súc", "Ngô rời", 3, 80, 6, 86, 11.375)


def test_goods_revenue_respects_month_and_issued_filter(report):
    monthly = workbook(report, month=2)["DT mặt hàng"]
    assert monthly["C2"].value == "THÁNG 02 NĂM 2028"
    assert [c.value for c in monthly[6][3:]] == [4, -11, 122, 111, 2.124]
    assert "Than" not in {c.value for c in monthly["C"]}
    issued = workbook(report, mode="issued")["DT mặt hàng"]
    assert "đã phát hành" in issued["A3"].value
    assert [c.value for c in issued[6][3:]] == [1, 3210, 256, 3466, 1.5]
    empty = workbook(report, mode="issued", month=2)["DT mặt hàng"]
    assert [c.value for c in empty[6][3:]] == [0, 0, 0, 0, None]


def test_goods_splits_replace_one_source_per_mode_and_month(report):
    first, second = report["months"]
    first["posted"] = stats({"002": {"cl": [600, 48]}}, {
        "KALY": goods(2.125, {"cl": 2.125}, net=600, vat=48, lines=3),
    })
    second["posted"] = stats({"002": {"bt": [-50, -4]}}, {
        "KALY": goods(None, {}, net=-50, vat=-4),
    })
    first["issued"] = deepcopy(first["posted"])
    original = workbook(report)
    first["posted"]["goods_splits"] = {"KALY": [
        dict(group="Hàng rời", type="Phân bón rời", lines=1, net=100, vat=8, tonQty=0),
        dict(group="Hàng bao", type="Phân bón", lines=1, net=300, vat=24, tonQty=2.125),
        dict(group="Chờ xác nhận", type="Phân bón chưa rõ quy cách", lines=1, net=200, vat=16, tonQty=None),
    ]}
    before = deepcopy(report)
    book = workbook(report)
    assert report == before
    for sheet in book.worksheets[:-1]:
        assert list(sheet.values) == list(original[sheet.title].values)
    sheet = book["DT mặt hàng"]
    assert "bổ sung quy cách" in sheet["A4"].value
    assert [c.value for c in sheet[6][3:]] == [4, 550, 44, 594, 2.125]
    assert [row for row in sheet.values if row[2] == "KALY"] == [
        ("Hàng rời", "Phân bón rời", "KALY", 1, 100, 8, 108, 0),
        ("Hàng bao", "Phân bón", "KALY", 1, 300, 24, 324, 2.125),
        ("Chờ xác nhận", "Phân bón chưa rõ quy cách", "KALY", 2, 150, 12, 162, None),
    ]
    for other in (workbook(report, month=2), workbook(report, mode="issued")):
        sheet = other["DT mặt hàng"]
        assert "bổ sung quy cách" not in sheet["A4"].value
        assert [row[0] for row in sheet.values if row[2] == "KALY"] == ["Chờ xác nhận"]


def test_blank_source_confirmations_keep_the_source_audit_and_only_count_the_remainder_once(report):
    missing = "Chưa xác định mặt hàng"
    blank = "Trống tên trên Bravo"
    first, second = report["months"]
    first["posted"] = stats({"002": {"cl": [30, 2]}}, {
        "": goods(0, {"cl": 0}, net=30, vat=2, lines=2),
    })
    first["issued"] = stats({"002": {"cl": [40, 3]}}, {"": goods(0, {"cl": 0}, net=40, vat=3)})
    second["posted"] = stats({"002": {"bt": [150, 12]}}, {
        "": goods(None, {}, net=50, vat=4),
        "Đá": goods(1.25, {"bt": 1.25}, net=100, vat=8),
    })
    original = workbook(report)
    stone = dict(group="Hàng rời", type="Đá trắng", lines=1, net=40, vat=3, tonQty=0)
    first["posted"]["goods_splits"] = {"": [stone, dict(group=missing, type=missing, lines=1,
                                                       net=-10, vat=-1, tonQty=None)]}
    first["issued"]["goods_splits"] = {"": [stone]}
    second["posted"]["goods_splits"] = {"Đá": [dict(stone, net=100, vat=8, tonQty=1.25)]}
    before = deepcopy(report)
    book = workbook(report)
    assert report == before
    for source in book.worksheets[:-1]:
        assert list(source.values) == list(original[source.title].values)
    sheet = book["DT mặt hàng"]
    assert "phân loại 1 dòng trống tên" in sheet["A4"].value
    assert "bổ sung quy cách cho 1 dòng" in sheet["A4"].value
    assert tuple(sheet.values)[5][3:] == (4, 180, 14, 194, 1.25)
    details = [row for row in sheet.values if row[2] in (blank, missing, "Đá")]
    assert details == [
        ("Hàng rời", "Đá trắng", blank, 1, 40, 3, 43, 0),
        ("Hàng rời", "Đá trắng", "Đá", 1, 100, 8, 108, 1.25),
        (missing, missing, missing, 2, 40, 3, 43, None),
    ]
    posted = workbook(report, month=1)["DT mặt hàng"]
    assert next(row[3:] for row in posted.values if row[2] == missing) == (1, -10, -1, -11, None)
    issued = workbook(report, mode="issued", month=1)["DT mặt hàng"]
    assert all(row[0] != missing for row in issued.values)
    assert next(row[3:] for row in issued.values if row[2] == blank) == (1, 40, 3, 43, 0)
    assert "bổ sung quy cách" not in issued["A4"].value


def test_blank_source_split_exports_only_the_requested_quarter(report):
    report["asOf"] = "16:10 ngày 18/04/2028"
    april = stats({"002": {"bt": [500, 40]}}, {"": goods(2.5, {"bt": 2.5}, net=500, vat=40)})
    report["months"].extend([dict(month=3, posted=stats({}, {}), issued=stats({}, {})),
                             dict(month=4, posted=april, issued=deepcopy(april))])
    april["goods_splits"] = {"": [dict(group="Hàng rời", type="Than", lines=1, net=500, vat=40, tonQty=2.5)]}
    for mode, quarter, confirmed in [("posted", 1, False), ("posted", 2, True), ("issued", 2, False)]:
        sheet = load_workbook(BytesIO(export_report(report, mode, 0, quarter=quarter)))["DT mặt hàng"]
        assert ("phân loại 1 dòng trống tên" in sheet["A4"].value) == confirmed
        if quarter == 2:
            assert tuple(sheet.values)[5][3:] == (1, 500, 40, 540, 2.5)
            detail = next(row for row in sheet.values if row[3] == 1 and row[2])
            assert detail[2] == ("Trống tên trên Bravo" if confirmed else "Chưa xác định mặt hàng")


def _alerts(sheet):
    return [c.value for c in sheet["A"] if c.fill.fgColor.rgb.endswith("FFF2D8")]


def test_monthly_vat_and_status_notes_never_create_amount_rows(report):
    before = workbook(report)
    report["months"][0]["posted"].update(
        taxMismatch=2, vatDelta=-1046, vatOnlyCount=1, vatOnly=125,
        invoiceStatuses={"0": dict(docs=1, lines=2, net=3708, vat=297, missingNumbers=1, matchingReferences=0),
                         "1": dict(docs=2, lines=3, net=2456, vat=197, missingNumbers=2, matchingReferences=1)})
    book = workbook(report)
    assert book.sheetnames == before.sheetnames
    first = book["T01.2028"]
    assert list(first.values)[:before[first.title].max_row] == list(before[first.title].values)
    assert all(v is None for row in list(first.values)[before[first.title].max_row:] for v in row[1:])
    notes = _alerts(first)
    assert len(notes) == 4
    assert "2 chứng từ lệch VAT" in notes[0] and "-1.046 đồng" in notes[0]
    assert "VAT theo dòng" in notes[0] and "trừ VAT đầu chứng từ" in notes[0]
    assert "125 đồng" in notes[1] and "trước VAT bằng 0" in notes[1]
    assert "1 chứng từ chưa phát hành" in notes[2] and "3.708 đồng" in notes[2]
    assert "2 chứng từ đã phát hành trống số hóa đơn" in notes[3] and "Cần kiểm tra thêm 1" in notes[3]
    assert not _alerts(book["T02.2028"])
    assert list(book["T02.2028"].values) == list(before["T02.2028"].values)


def test_vat_difference_unknown_zero_and_missing_invoice_number_on_issued(report):
    report["months"][0]["issued"].update(
        taxMismatch=1, invoiceStatuses={"1": dict(docs=1, lines=1, net=3210, vat=256,
                                                 missingNumbers=1, matchingReferences=1)})
    report["months"][1]["issued"].update(taxMismatch=2, vatDelta=0, vatOnlyCount=0, vatOnly=0)
    book = workbook(report, mode="issued")
    first, second = _alerts(book["T01.2028"]), _alerts(book["T02.2028"])
    assert len(first) == 2 and "Chưa có số chênh lệch" in first[0]
    assert "trống số hóa đơn" in first[1] and "Cần kiểm tra thêm" not in first[1]
    assert len(second) == 1 and "bằng 0 đồng" in second[0]


def test_quantities_flag_repeats_and_missing_without_removing_lines(report):
    report["months"][1]["posted"]["repeatTons"] = 2
    book = workbook(report, month=2)
    sheet = book["SL 02"]
    notes = _alerts(sheet)
    assert len(notes) == 1 and "3 dòng thiếu số lượng" in notes[0]
    assert "2 chứng từ lặp số tấn" in notes[0]
    assert any("Ô trống" in str(cell.value) and "Số 0" in str(cell.value) for cell in sheet["A"])
    assert sheet["E6"].value == 2.124 and sheet["H6"].value == 14.469
    assert not _alerts(workbook(report, mode="issued")["SL 01"])


def test_cargo_review_describes_only_selected_month_without_adding_totals(report):
    selected = stats({"002": {"cl": [138, 11], "bt": [300, 24]}, "005": {"vp": [1234, 99]}}, {
        "Gỗ viên nén": goods(1234.125, {"cl": 1234.125}, net=150, vat=12),
        "Đá": goods(2.5, {"bt": 2.5}, net=300, vat=24),
        "": goods(-.125, {"cl": -.125}, missing=1, net=-12, vat=-1, lines=2),
        "Dịch vụ không gắn mặt hàng": goods(None, {}, net=1234, vat=99, lines=2),
    })
    selected.update(taxMismatch=1, vatDelta=1)
    report["months"][1]["posted"] = selected
    baseline = workbook(report, month=2)
    selected["cargoReview"] = {
        "alias": dict(lines=1, net=150, vat=12, tonQty=1234.125),
        "inferred": dict(lines=1, net=300, vat=24, tonQty=2.5),
        "service": dict(lines=2, net=1234, vat=99, tonQty=None),
    }
    book = workbook(report, month=2)
    assert book.sheetnames == baseline.sheetnames
    for sheet in book.worksheets[:2]:
        rows = list(sheet.values)
        assert rows[:-1] == list(baseline[sheet.title].values)
        assert all(cell is None for cell in rows[-1][1:])
    revenue, quantities, by_goods = book.worksheets
    assert list(by_goods.values) == list(baseline[by_goods.title].values)
    assert "tháng 02 đã gồm 2 dòng dịch vụ" in revenue["A"][-1].value
    assert "1.234 đồng trước VAT" in revenue["A"][-1].value
    assert quantities["E6"].value == 1236.5 and quantities["H6"].value == 1248.845
    assert "Dịch vụ không gắn mặt hàng" not in [cell.value for cell in quantities["B"]]
    note = quantities["A"][-1].value
    assert "tháng 02" in note and "1.234,125 tấn theo mã ngoài danh mục" in note
    assert "2,500 tấn phân loại theo mô tả" in note and "-0,125 tấn chưa xác định mặt hàng" in note
    assert "1 dòng thiếu số lượng" in _alerts(quantities)[0]


def test_cargo_review_does_not_copy_previous_mode_month_or_empty_groups(report):
    original = workbook(report)
    issued = workbook(report, "issued")
    report["months"][0]["posted"]["cargoReview"] = {
        "inferred": dict(lines=1, net=1001, vat=80, tonQty=12.345),
        "service": dict(lines=1, net=1000, vat=80, tonQty=None),
    }
    report["months"][1]["posted"]["cargoReview"] = {
        "alias": dict(lines=0, net=0, vat=0, tonQty=None),
        "inferred": dict(lines=1, net=-11, vat=-1, tonQty=0),
        "service": dict(lines=0, net=0, vat=0, tonQty=None),
    }
    updated = workbook(report)
    assert "12,345 tấn" in updated["SL 01"]["A"][-1].value
    assert "0,000 tấn" not in updated["SL 01"]["A"][-1].value
    for sheet in workbook(report, month=2).worksheets[:2]:
        assert list(sheet.values) == list(original[sheet.title].values) == list(updated[sheet.title].values)
    assert list(original["DT mặt hàng"].values) == list(updated["DT mặt hàng"].values)
    for sheet in workbook(report, "issued"):
        assert list(sheet.values) == list(issued[sheet.title].values)


@pytest.mark.parametrize("mode,month", [("posted", -1), ("issued", 3), ("posted", 13),
                                         ("bad", 1), ("posted", True)])
def test_invalid_or_unavailable_selection_is_not_substituted(report, mode, month):
    with pytest.raises(ValueError):
        export_report(report, mode, month)
