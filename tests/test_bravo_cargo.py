"""Sales classification is additive only as a partition of the existing rows."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unicodedata import normalize
import json

import pytest

from backend.bravo.cargo import CONTAINER_MOVES, SERVICE_GROUP, classify
from backend.bravo.model import pending_months
from backend.bravo.reconcile import reconcile


CATALOGUE = [(14558655, "GVNEN", "Gỗ viên nén"), (2117, "CO", "Cont"),
             (2126, "U", "UREA"), (2129, "NPK", "NPK"), (2125, "KALY", "KALY"),
             (2118, "Q", "Quặng"), (9000, "T", "Than")]
PELLETS = dict(group_id=2235, group_code="GVN", group_parent=2008,
               group_parent_name="Tien Luong", group_name="Gỗ viên nén")
MOORING = dict(service=1555, service_name="Phí buộc/cởi dây", category="010", uom="Lần")
CONT = dict(service=1154, service_name=CONTAINER_MOVES[1154], category="001", uom="Cont")


def row(**changes):
    fields = dict(doc=24, copies=1, booked=date(2026, 1, 8), invoice_status=1, gross_weight=None,
                  invoice_number="private", matching_reference=0, gross=108, subtotal=100, vat=8, line=1,
                  account="51131", category="002", amount=100, tax=8, service=1246,
                  service_name="Dịch vụ Bốc xếp tàu - kho", canteen=0, uom="Tấn", qty=Decimal("1.25"),
                  group_id=None, group_code=None, group_name=None, group_parent=None, group_parent_name=None,
                  commodity=None, cargo_name=None, header_description="", detail_description="")
    return SimpleNamespace(**{**fields, **changes})


def resolve(fields, catalogue=CATALOGUE):
    return classify([row(**fields)], catalogue)[0]


def test_only_document_match_flag_survives_classification():
    raw = [row(doc=1, line=1), row(doc=1, line=2), row(doc=2, line=3)]
    for item in raw:
        item.doc_no, item.attachment_no, item.doc_serial = "000724", "724", "private-serial"
    regular = classify(raw, CATALOGUE)
    matched = classify(raw, CATALOGUE, matched_docs={1})
    assert [line.document_match for line in matched] == [True, True, False]
    assert [line._replace(document_match=False) for line in matched] == regular
    assert "private-serial" not in str(matched) and "000724" not in str(matched)
    editor = classify(raw, CATALOGUE, spec_documents={1: ("724", "QA/26")})
    assert [r.spec_document for r in editor] == [("724", "QA/26"), ("724", "QA/26"), None]
    assert [r._replace(spec_document=None) for r in editor] == regular


def test_only_verified_group_alias_can_resolve_outside_the_goods_tree():
    item = resolve(PELLETS)
    assert (item.cargo_name, item.commodity, item.cargo_source) == ("Gỗ viên nén", 14558655, "alias")
    for key in PELLETS:
        assert resolve({**PELLETS, key: None}).commodity is None
    for catalogue in (CATALOGUE[1:], [(14558655, "other", "Gỗ viên nén")],
                      CATALOGUE + [(77, "GV", "GỖ VIÊN NÉN")]):
        assert resolve(PELLETS, catalogue).commodity is None
    assert resolve(dict(group_id=7201, group_name="Gỗ viên nén", header_description="Bốc xếp NPK")).commodity is None


@pytest.mark.parametrize("fields,label", [
    (dict(header_description=normalize("NFD", "  CƯỚC  BỐC XẾP   UREA ")), "UREA"),
    (dict(detail_description="Bốc xếp NPK"), "NPK"),
    (dict(header_description="Vận chuyển Kaly tàu A01", service=2343,
          service_name="Cước vận chuyển", category="009"), "KALY"),
    (dict(detail_description="Cước tàu A vận chuyển quặng sắt từ cảng X đến cảng Y theo hợp đồng A và B",
          service=1938, service_name="Cước dịch vụ bốc xếp trọn gói", category="009"), "Quặng"),
    (CONT, "Cont"),
])
def test_explicit_phrases_or_exact_container_service(fields, label):
    item = resolve(fields)
    assert (item.cargo_name, item.cargo_source) == (label, "inferred")
    assert not hasattr(item, "header_description") and not hasattr(item, "detail_description")


@pytest.mark.parametrize("changes", [
    {"detail_description": "Không bốc xếp Urea"}, {"detail_description": "Giảm cước bốc xếp Urea"},
    {"detail_description": "Bốc xếp Urea/phân lân"}, {"detail_description": "Phí đóng gói phân lân"},
    {"detail_description": "Bốc xếp UREA huỷ"}, {"detail_description": "Bốc xếp Kaly"},
    {"header_description": "Bốc xếp Urea + NPK"}, {"header_description": "Cước bốc xếp tàu UREA"},
    {"header_description": "Cước bốc xếp Kaly rời"}, {"header_description": "Cước bốc xếp Urea và than"},
    {"service": 0}, {"service_name": "Tên mới"}, {"uom": "M3"}, {"qty": None}, {"amount": -1},
    {"category": "005"}, {"invoice_status": 3}, {"invoice_status": 4}, {"invoice_status": 6},
    {"invoice_status": 7}, {"invoice_status": 9}, {"invoice_status": None}, {"invoice_status": 99},
])
def test_weak_hints_and_adjustments_are_never_used(changes):
    item = resolve({"header_description": "Cước bốc xếp Urea", **changes})
    assert item.cargo_source is None and item.commodity is None


def test_conflicts_preserve_the_original_and_do_not_spread_a_header_hint():
    primary = row(**MOORING, commodity=9000, cargo_name="Than", group_id=9000,
                  header_description="Cước bốc xếp Urea")
    second = row(line=2, header_description="Cước bốc xếp Urea")
    left, right = classify([primary, second], CATALOGUE)
    assert left.commodity == 9000 and left.cargo_source is None and right.commodity is None
    assert left.cargo_issue is None and right.cargo_issue == "ambiguous"
    assert resolve({**CONT, "uom": "Cont 40"}).commodity is None
    assert resolve({**CONT, "service": 1163, "service_name": CONTAINER_MOVES[1163],
                    "uom": "Cont 20"}).commodity is None
    assert resolve({**CONT, "detail_description": "Bốc xếp Than"}).commodity is None


@pytest.mark.parametrize("name,expected", [("UREA", 2126), ("NPK", 2129)])
def test_sling_in_service_template_is_equipment_not_a_second_cargo(name, expected):
    cat = CATALOGUE + [(3551, "D", "Dây Sling")]
    header = f"Cước bốc xếp {name} tàu Test 01"
    detail = "Dịch vụ bốc xếp tàu - kho ( bằng dây sling )"
    first = row(header_description=header, detail_description=detail)
    second = row(header_description=header, line=2, service=1248,
                 service_name="Dịch vụ giao nhận ủy thác", category="004")
    matches = classify([first, second], cat)
    assert [(line.commodity, line.cargo_source) for line in matches] == [(expected, "inferred")] * 2
    for changed in (detail + " và than", "Dịch vụ bốc xếp tàu - xe (bằng dây sling)",
                    "Bốc xếp dây sling", "Đóng gói hàng"):
        assert resolve(dict(header_description=header, detail_description=changed), cat).commodity is None
    first.commodity = first.group_id = 3551
    first.cargo_name = "Dây Sling"
    a, b = classify([first, second], cat)
    assert a.commodity == 3551 and a.cargo_source is None and b.commodity is None
    assert b.cargo_issue == "ambiguous"


def test_abbreviated_ure_requires_specific_header_and_unambiguous_catalogue():
    header = "Cước bốc xếp URE ( A ) tàu Test 01"
    assert resolve(dict(header_description=header)).commodity == 2126
    assert resolve(dict(header_description=header), CATALOGUE + [(123, "ALT", "URE")]).commodity is None
    for text in ("URE", "Cước bốc xếp tàu URE", header + " và NPK", header + " thay thế"):
        assert resolve(dict(header_description=text)).commodity is None


@pytest.mark.parametrize("service,name,unit", [
    (1325, "Bốc xếp Con't - con't", "Cont 40"), (4692, "Cont 45", "Cont 45"),
])
def test_container_yard_moves_require_a_matching_verb_unit_and_service(service, name, unit):
    fields = dict(service=service, service_name=name, uom=unit, category="001",
                  header_description="Cước nâng hạ cont")
    for text in ("", "Nâng bãi cảng - Ô tô ( Cont hàng )", "Hạ ôtô - bãi (cont rỗng )"):
        item = resolve(dict(fields, detail_description=text))
        assert (item.commodity, item.cargo_source) == (2117, "inferred")
    for changes in (dict(header_description="Đóng hàng cont"), dict(detail_description="Rút hàng"),
                    dict(detail_description="Hạ ôtô - bãi (cont rỗng) kèm hàng"),
                    dict(header_description=""), dict(uom="Cont"), dict(service_name="Cont"),
                    dict(uom="Cont 45" if service == 1325 else "Cont 40"), dict(amount=0),
                    dict(invoice_status=3), dict(invoice_status=7), dict(qty=-1),
                    dict(category="009"), dict(group_id=999)):
        assert resolve(fields | changes).commodity is None
    assert resolve(fields | dict(group_id=2291, commodity=2291, cargo_name="Gỗ đóng kiện")).commodity == 2291


@pytest.mark.parametrize("service", [1659, 1758, 1759])
def test_container_vessel_yard_moves_keep_direct_groups_and_reject_conflicts(service):
    fields = dict(service=service, service_name=CONTAINER_MOVES[service], uom="Cont", category="001")
    assert resolve(fields).commodity == 2117
    for changes in (dict(service_name="Khác"), dict(uom="Tấn"), dict(category="002"),
                    dict(header_description="Bốc xếp Than"), dict(invoice_status=6)):
        assert resolve(fields | changes).commodity is None


@pytest.mark.parametrize("changes,issue", [
    ({}, "no_description"), ({"invoice_status": 6}, "adjustment"), ({"invoice_status": 4}, "status"),
    ({"qty": None}, "values"), ({"group_id": 666}, "unrecognized_code"),
    ({"detail_description": "private"}, "unmatched"),
    ({"detail_description": "Bốc xếp NPK và Urea"}, "ambiguous"),
])
def test_unassigned_rows_keep_only_safe_reason_codes(changes, issue):
    item = resolve(changes)
    assert item.cargo_issue == issue and not item.cargo_name and "private" not in item.cargo_issue


def test_service_only_requires_consistent_id_title_category_and_non_tonne_unit():
    assert resolve(MOORING).cargo_name == SERVICE_GROUP
    for fields in ({"category": "002"}, {"service": 1}, {"service_name": "Buộc dây khác"},
                   {"uom": "Tấn"}, {"uom": None}, {"group_id": 999}):
        assert resolve({**MOORING, **fields}).cargo_source is None


# These combinations describe a service, not the contents of a container.
# Every participant on a synthetic voucher shares the same header.
def document(header, *lines):
    catalogue = CATALOGUE + [(2127, "NH", "Nắp hầm")]
    return classify([row(line=i, header_description=header, **fields)
                     for i, fields in enumerate(lines, 1)], catalogue)


def test_weighing_pair_requires_both_distinct_container_fees_and_no_other_lines():
    title = "Phí cân hàng tàu Test 01 ( A 2 )"
    a = dict(service=1038, category="004", service_name="Phí cân hàng (xuất thẳng tàu)", uom="Cont")
    b = dict(a, service=1053, service_name="Phí cân hàng (nhập chờ xuất)")
    assert [r.commodity for r in document(title, a, b)] == [2117, 2117]
    for lines in ((a,), (a, a), (a, b, b), (a, b, CONT)):
        assert document(title, *lines)[0].commodity is None
    for changes in (dict(copies=2), dict(service_name="Cân hàng khác"), dict(uom="Tấn"),
                    dict(category="002"), dict(qty=0), dict(amount=-1), dict(invoice_status=3),
                    dict(account="51132"), dict(group_id=98), dict(detail_description="Bốc xếp"),
                    dict(group_id=9000, commodity=9000, cargo_name="Than")):
        assert document(title, a, b | changes)[0].commodity is None
    for header in ("", "Cân hàng tàu X", "Phí cân hàng tàu X và Y", "Phí cân hàng tàu X UREA"):
        assert document(header, a, b)[0].commodity is None


def test_hatch_fee_requires_confirmed_quay_move_and_preserves_real_hatch_goods():
    title = "Cước bốc xếp tàu Test 01 ( X 2 )"
    fee = dict(service=864, category="001", service_name="Đóng/mở hầm tàu", uom="Nắp")
    crane = dict(fee, detail_description="Phí cẩu bờ đóng/mở nắp hầm tàu Test 01 (X/Y)")
    for line in (fee, crane, dict(fee, detail_description="Đóng/mở hầm tàu (01/02)")):
        matches = document(title, line, CONT, MOORING)
        assert [(r.commodity, r.cargo_source) for r in matches] == [
            (2117, "inferred"), (2117, "inferred"), (None, "service")]
        assert document(title, line)[0].commodity is None
    for other in (dict(CONT, uom="Tấn"), dict(CONT, service=1159, service_name=CONTAINER_MOVES[1159]),
                  dict(CONT, service_name="Khác"), dict(CONT, group_id=9000, commodity=9000, cargo_name="Than")):
        assert document(title, fee, other)[0].commodity is None
    for extra in (" và NPK", " kèm theo hàng", " Than", " điều chỉnh"):
        changed = dict(crane, detail_description=crane["detail_description"] + extra)
        assert all(r.commodity is None for r in document(title, changed, CONT))
    direct = dict(crane, commodity=2127, cargo_name="Nắp hầm", group_id=2127)
    assert [r.commodity for r in document(title, direct, CONT)] == [2127, None]
    assert document(title, crane, CONT, dict(service=871, service_name="Bốc xếp"))[0].commodity is None


@pytest.mark.parametrize("svc,size,peer,other", [(1833,"20F",4631,4632), (1834,"40F",4633,4634)])
def test_yard_transfer_needs_compatible_size(svc, size, peer, other):
    title = "Cước bốc xếp"
    move = dict(CONT, service=peer, service_name=CONTAINER_MOVES[peer])
    fee = dict(CONT, service=svc, service_name=f"Nâng đảo chuyển P.vụ BX tàu ({size})")
    detail = f"Nâng đảo chuyển P/vụ xuất nhập bãi ({size})"
    assert document(title, fee, move)[0].commodity == 2117
    assert document(title, dict(fee, detail_description=detail), move)[0].commodity == 2117
    assert document(title, dict(fee, detail_description=detail.replace(size, "45F")), move)[0].commodity is None
    assert document(title, fee)[0].commodity is None
    assert document(title, fee, dict(CONT, service=other, service_name=CONTAINER_MOVES[other]))[0].commodity is None


def test_transport_service_never_maps_from_unit_alone():
    line = dict(category="002", uom="Cont", service=3489, service_name="Cước vận chuyển")
    header = "Cước đóng hàng xe - cont"
    assert all(r.commodity == 2117 for r in document(header, line, line))
    for change in (dict(category="009"), dict(service_name="Vận chuyển"), dict(uom="Tấn"),
                   dict(detail_description="Tôn cuộn"), dict(group_id=4500), dict(invoice_status=6)):
        assert document(header, line, line | change)[0].commodity is None
    for text in ("Vận chuyển cont", "", "Cước đóng hàng xe - cont UREA"):
        assert document(text, line)[0].commodity is None


def test_specific_fee_labels_require_the_current_catalogue_and_positive_lines():
    coal = dict(service=915, service_name="Máy xúc Cảng vun than khi làm tàu", uom="Tấn", category="002")
    treatment = dict(service=14388975, service_name="Phí dịch vụ hun trùng cont", uom="Cont", category="009")
    current = CATALOGUE[:-1] + [(2116, "T", "Than")]
    assert resolve(coal).commodity is None
    for fields, value in ((coal, 2116), (treatment, 2117)):
        result = resolve(fields, current)
        assert result.commodity == value and result.cargo_source == "inferred"
        for changes in (dict(service_name="Khác"), dict(category="004"), dict(invoice_status=7),
                        dict(qty=0), dict(amount=None), dict(detail_description="Ghi chú khác")):
            assert resolve(fields | changes, current).commodity is None
    # No transfer to another line even with the same quantity on the same invoice.
    other = dict(service=894, service_name="Phí cân hàng", category="004")
    assert classify([row(**coal), row(line=2, **other)], current)[1].commodity is None


RENTAL = (
    dict(service=935, service_name="Phí thuê đất làm bãi tập kết đá", category="003", uom="M2"),
    dict(service=1018, service_name="Cước thuê kho CFS", category="003", uom="M2"),
    dict(service=933, service_name="Tiền công bảo vệ hàng trong bãi", category="012", uom="Tháng"),
)
PAIR_CATALOGUE = CATALOGUE + [(2130, "DR", "Đá rời"), (2135, "GA", "GAS"),
                              (2150, "TBAI", "Thuê Bãi"), (3551, "D", "Dây Sling")]
CO = dict(group_id=2117, group_code="CO", commodity=2117, cargo_name="Cont")
GAS = dict(group_id=2135, group_code="GA", commodity=2135, cargo_name="GAS")


def paired(header, *lines, catalogue=PAIR_CATALOGUE):
    return classify([row(line=i, header_description=header, **part)
                     for i, part in enumerate(lines, 1)], catalogue)


LIFT20 = dict(service=1284, service_name='Rút cont 20" - bãi', category="001",
              uom='Cont 20"', qty=Decimal("17"))
EMPTY20 = LIFT20 | CO | dict(detail_description="Nâng bãi cảng - ô tô ( Cont rỗng )")
FULL20 = LIFT20 | dict(detail_description="Hạ ô tô - bãi cảng ( Cont hàng )")
YARD = dict(service=3481, service_name="Nâng hạ Bãi - Ô tô", category="001", uom="Cont", qty=1)


@pytest.mark.parametrize("title,first,second", [
    ("Cước nâng hạ cont", EMPTY20, FULL20),
    ("Cước nâng/hạ cont", YARD, YARD),
])
def test_yard_pair_needs_two_matching_positive_issued_legs(title, first, second):
    expected = [(2117, None if first == EMPTY20 else "inferred"), (2117, "inferred")]
    a, b = paired(title, first, second)
    assert [(r.commodity, r.cargo_source) for r in (a, b)] == expected
    assert [r.qty for r in (a, b)] == [first["qty"], second["qty"]]
    assert paired(title, second, first)[0].cargo_source == "inferred"
    assert paired(title, second)[0].commodity is None
    assert paired(title, first, second, second)[1].commodity is None
    assert paired(title + " khác", first, second)[1].commodity is None
    assert paired(title, first, second, catalogue=PAIR_CATALOGUE + [(999, "X", "Cont")])[1].commodity is None
    for invalid in (dict(service=0), dict(service_name="Khác"), dict(uom="Tấn"), dict(account="51132"),
                    dict(category="002"), dict(invoice_status=3), dict(invoice_status=True), dict(copies=2),
                    dict(detail_description="Dịch vụ khác"), dict(amount=0), dict(qty=0), dict(qty=2),
                    dict(group_id=999), dict(group_code="OLD"), GAS):
        assert paired(title, first | invalid, second)[1].commodity is None
    for invalid in (dict(invoice_status=0), dict(invoice_status=6), dict(qty=Decimal("1.5"))):
        assert paired(title, first | invalid, second | invalid)[1].commodity is None
    raw = [row(header_description=title, **part) for part in (first, second)]
    assert classify(raw, PAIR_CATALOGUE)[1].commodity is None  # same source line twice
    raw[1].line = 2
    raw[1].header_description = "Khác"
    assert classify(raw, PAIR_CATALOGUE)[1].commodity is None


def test_container_lift_excludes_mixed_services_and_requires_anchor_on_the_empty_move():
    header = "Cước nâng hạ cont"
    unmarked = LIFT20 | dict(detail_description=EMPTY20["detail_description"])
    assert paired(header, unmarked, FULL20)[1].commodity is None
    assert paired(header, unmarked, FULL20 | CO)[0].commodity is None
    assert paired(header, EMPTY20, unmarked)[1].commodity is None
    customs = dict(service=229041, category="009", service_name="Phí dịch vụ hải quan cont",
                   account="51181", uom="Cont", qty=1)
    assert all(r.commodity is None for r in paired("Cước nâng/hạ cont", YARD, YARD, customs))
    typo = dict(service=1325, category="001", uom="Cont 40", service_name="Bốc xếp Con't - con't",
                detail_description="Hạ ô tô - bãi ( Cont rỗng ))", qty=7)
    assert paired(header, typo, dict(typo, detail_description="Nâng bãi - ôtô ( Cont hàng )"))[0].commodity is None


def test_stone_yard_requires_full_three_line_template_and_preserves_booking_date():
    rental = "Cước thuê bãi tháng 02/2026"
    result = paired(rental, *RENTAL)
    assert [(r.commodity, r.cargo_source) for r in result] == [(2130, "inferred")] * 3
    assert all(r.booked == date(2026, 1, 8) for r in result)
    assert paired("Thuê bãi đất tháng 1.2026", *RENTAL)[0].commodity == 2130
    for heading in ("Cước thuê bãi tháng 13/2026", "Thuê bãi", rental + " và Than", rental + " điều chỉnh",
                    "Thuê bãi tháng 01/2025", "Thuê bãi tháng 07/2026"):
        assert not any(r.commodity for r in paired(heading, *RENTAL))
    for group in (RENTAL[:2], RENTAL + RENTAL[:1], (RENTAL[0], RENTAL[0], RENTAL[2])):
        assert not any(r.commodity for r in paired(rental, *group))
    for modified in (dict(account="51132"), dict(copies=2), dict(amount=0), dict(qty=-1),
                     dict(category="002"), dict(invoice_status=6), dict(invoice_status=0),
                     dict(service_name="Khác"), dict(uom="Tấn"), dict(group_id=999),
                     dict(detail_description="Hàng khác"), GAS,
                     dict(group_id=999, commodity=999, group_code="DR", cargo_name="Đá rời")):
        assert paired(rental, RENTAL[0], RENTAL[1] | modified, RENTAL[2])[0].commodity is None
    for cat in (CATALOGUE, CATALOGUE + [(2130, "BAD", "Đá rời")],
                PAIR_CATALOGUE + [(999, "D2", "ĐÁ RỜI")]):
        assert paired(rental, *RENTAL, catalogue=cat)[0].commodity is None


def test_container_warehouse_keeps_inconsistent_details_and_sling_separate():
    a = dict(service=1912, service_name="Dịch vụ bốc xếp cont 20''-kho", uom="Cont")
    b = dict(service=1248, service_name="Dịch vụ giao nhận ủy thác", uom="Tấn", category="004")
    h = "Cước bốc xếp cont - kho"
    assert [r.commodity for r in paired(h, a, b)] == [2117, 2117]
    assert paired(h, a)[0].commodity is None
    assert paired(h, a, dict(b, detail_description="Ghi chú"))[0].commodity is None
    assert not any(r.commodity for r in paired(h, dict(a, detail_description="Dây Sling"), b))
    old = "Đóng rút cont - kho"
    detail = "Dịch vụ bốc xếp cont 20'' - kho X"
    assert paired(old, dict(a, detail_description=detail), b)[1].commodity == 2117
    sling = dict(a, detail_description=detail + " (Dây Sling)")
    assert not any(r.commodity for r in paired(old, sling, b, catalogue=CATALOGUE))
    assert paired(h, a | CO | {"group_code": "ERR"}, b)[1].commodity is None
    for suffix in (" (Dây Sling)", " + Than", " (điều chỉnh)"):
        assert not any(r.commodity for r in paired(old, dict(a, detail_description=detail + suffix), b))


@pytest.mark.parametrize("service,unit,title", [
    (952, "Chuyến", "Phí bảo vệ đường ống và đảm bảo ANTT"),
    (14501375, "Tấn", "Phí đảm bảo ANTT"),
])
def test_gas_security_fee_needs_original_gas_assignment(service, unit, title):
    h = "Hàng thông qua cảng tàu Test Gas"
    line = dict(service=928, service_name="Hàng thông qua Cảng", category="012", uom="Tấn",
                qty=20, detail_description="Hàng thông qua cảng ( tàu Test Gas )")
    fee = dict(service=service, service_name=title, category="012", uom=unit, qty=20 if unit == "Tấn" else 1)
    result = paired(h, fee, line | GAS)
    assert [(v.commodity, v.cargo_source) for v in result] == [(2135, "inferred"), (2135, None)]
    for anchor in (line, line | CO, line | GAS | {"group_code": "X"}):
        assert paired(h, anchor, fee)[1].commodity is None
    assert paired(h.replace("Test", "Other"), line | GAS, fee)[1].commodity is None
    assert paired(h, line | GAS, dict(fee, qty=2))[1].commodity is None
    assert paired(h, line | GAS, fee, fee)[1].commodity is None


def test_semicolons_in_stuffing_template_need_confirmed_steps_and_direct_peer():
    title = "Cước đóng hàng xe - cont"
    first = "Đóng hàng xe – container 20 feet; nâng hạ thử bãi tại cảng AB theo số X"
    other = ("Đóng hàng xe – container 20 feet; nâng hạ container bãi cảng ↔ xe; "
             "vận chuyển bãi cảng ↔ kho tại cảng AB theo số Y")
    base = dict(service=1838, service_name="Nâng hạ phục vụ đóng rút cont", category="001", uom="Cont",
                detail_description=first)
    anchor = base | CO
    assert [r.commodity for r in paired(title, anchor, base, dict(base, detail_description=other))] == [2117] * 3
    long_only = dict(base, detail_description=other)
    assert paired(title, long_only | CO, long_only)[1].commodity is None
    assert paired(title, base, base)[0].commodity is None
    assert paired(title, base, base | GAS)[0].commodity is None
    for change in (first.replace("thử", "khác"), first + "; thêm dịch vụ", other + " và than",
                   first + " NPK", first.replace("20", "40"), first + " thay thế"):
        assert paired(title, anchor, dict(base, detail_description=change))[1].commodity is None


def test_tally_needs_matching_direct_line_and_nonpositive_discounts_stay_unassigned():
    line = dict(service=4637, category="004", service_name="Dịch vụ kiểm đếm hàng tại Cảng",
                detail_description="Dịch vụ kiểm đếm hàng tại cảng AB theo số X")
    assert paired("Kiểm đếm (1 cont)", line | CO, line)[1].commodity == 2117
    for header in ("Kiểm đếm ngoài cont", "Kiểm đếm trừ (1 cont)", "Hàng khác (1 cont)", "Kiểm đếm (0 cont)"):
        assert paired(header, line | CO, line)[1].commodity is None
    assert paired("Kiểm đếm (1 cont)", line, line)[1].commodity is None
    assert paired("Kiểm đếm (1 cont)", line | CO, dict(line, amount=-1))[1].commodity is None
    discount = dict(service=1850, service_name="Khấu trừ giảm giá", qty=0, amount=-10)
    sale = dict(group_id=2125, commodity=2125, cargo_name="KALY", group_code="KALY")
    assert paired("Cước bốc xếp tàu Test", sale, discount)[1].commodity is None


KALY_BILL = (
    dict(service=897, service_name="Bốc xếp kho - tàu", qty=Decimal("100.25")),
    dict(service=900, service_name="Bốc xếp xe - tàu", qty=Decimal("150")),
    dict(service=1031, service_name="Phí giao nhận ủy thác", category="004", qty=Decimal("200.5")),
    dict(service=1059, service_name="Bốc xếp xe - kho", category="003", qty=Decimal("100.25")),
)
SCALE = dict(service=885, service_name="Phí cân hàng", category="004")
COIL_BILL = (
    dict(service=878, service_name="Bốc xếp tàu - xe"),
    dict(service=4596, service_name="Nâng xếp hóng", category="007", uom="Ka", qty=2),
)
COIL_CATALOGUE = PAIR_CATALOGUE + [(3492, "TCUON", "Tôn cuộn")]
SHIP = "Cước bốc xếp tàu TEST 1"


def test_whole_kaly_invoice_requires_matching_movements_and_does_not_decide_throughput():
    a, b, fee, shed = KALY_BILL
    for parts in (KALY_BILL, (SCALE, b, a, fee, dict(shed, category="002", detail_description="Bốc xếp xe hạ kho"))):
        result = paired(SHIP, *parts)
        assert all(r.commodity == 2125 and r.cargo_source == "inferred" for r in result)
        assert [r.qty for r in result] == [p.get("qty", Decimal("1.25")) for p in parts]
    for parts in ((a, b, shed), (a, b, fee), (fee,), (b,), (*KALY_BILL, b),
                  (a, b, dict(fee, qty=200), shed), (a, b, fee, dict(shed, qty=150)),
                  (a, b, dict(fee, uom="Bao"), shed), (a, b, dict(fee, account="51132"), shed),
                  (a, b, fee, dict(shed, detail_description="Bốc xếp xe - tàu")),
                  (a, b, fee, dict(shed, category="004")), (*KALY_BILL, dict(SCALE, amount=0))):
        assert all(r.commodity is None for r in paired(SHIP, *parts))
    for title in ("Cước khác", SHIP + " và Than", SHIP + " điều chỉnh", SHIP + " Kaly rời"):
        assert all(r.commodity is None for r in paired(title, *KALY_BILL))
    reversed_moves = (a, dict(b, detail_description="Bốc xếp xe hạ kho"), fee,
                      dict(shed, detail_description="Bốc xếp xe - tàu", category="002"))
    assert all(r.commodity is None for r in paired(SHIP, *reversed_moves))
    assert paired(SHIP, a | GAS, b, fee, shed)[1].commodity is None
    assert paired(SHIP, a, b, fee, shed, catalogue=CATALOGUE + [(999, "OLD", "KALY")])[0].commodity is None
    assert paired(SHIP, *(dict(l, invoice_status=0) for l in KALY_BILL))[0].commodity is None


@pytest.mark.parametrize("heading,parts,expected", [
    (SHIP, KALY_BILL, 2125), ("Cước thuê bãi tháng 02/2026", RENTAL, 2130),
])
def test_paid_pending_cargo_still_requires_the_exact_combination(heading, parts, expected):
    paid = [dict(p, invoice_status=2) for p in parts]
    assert all(r.commodity == expected and r.invoice_status == 2 for r in paired(heading, *paid))
    for change in (dict(invoice_status=1), dict(service_name="Khác"), dict(amount=-1), dict(qty=0)):
        assert not any(r.commodity for r in paired(heading, paid[0] | change, *paid[1:]))


def test_coils_keep_original_issue_status_and_need_the_matching_machine_service():
    a, b = COIL_BILL
    for status in (0, 1):
        main = dict(a, invoice_status=status)
        machine = dict(b, invoice_status=status, detail_description="Thuê máy nâng xếp hóng")
        rows = paired("Cước BX tàu TEST", main, machine, catalogue=COIL_CATALOGUE)
        assert [(r.commodity, r.invoice_status) for r in rows] == [(3492, status)] * 2
        assert all(r.cargo_source == "inferred" for r in rows)
    for invalid in (dict(qty=1.5), dict(uom="Tấn"), dict(category="012"), dict(invoice_status=0),
                    dict(service_name="Thuê máy khác"), dict(detail_description="Dịch vụ khác"),
                    dict(group_id=999, commodity=999, group_code="TCUON", cargo_name="Tôn cuộn")):
        assert paired(SHIP, a, b | invalid, catalogue=COIL_CATALOGUE)[0].commodity is None
    for status in (2, 3, 6, True):
        assert paired(SHIP, dict(a, invoice_status=status), dict(b, invoice_status=status),
                      catalogue=COIL_CATALOGUE)[0].commodity is None
    assert paired(SHIP, a, catalogue=COIL_CATALOGUE)[0].commodity is None
    assert paired(SHIP, a, b)[0].commodity is None
    assert paired(SHIP, a, b, catalogue=CATALOGUE + [(3492, "OTHER", "Tôn cuộn")])[0].commodity is None


@pytest.mark.parametrize("note_service,note_name,note_unit", [
    (1232, "Bốc xếp,gạt hàng,hàng qua cân,sử dụng cẩu cảng", "Tấn"),
    (1235, "Gạt hàng,thuê máy", ""),
])
def test_kaly_trucks_require_a_matching_route_and_exclude_the_zero_value_note(note_service, note_name, note_unit):
    header = "Vận chuyển KALY tàu Test 1"
    route = "Cước vận chuyển từ kho A cảng X sang bãi B cảng Y (Tàu Test 1) bao gồm các xe sau:"
    truck = dict(service=2343, account="51181", service_name="Cước vận chuyển", category="009",
                 invoice_status=0, detail_description="00X 00001")
    note = dict(service=note_service, account="51181", service_name=note_name, category="009", uom=note_unit,
                invoice_status=0, detail_description=route, qty=0, amount=0, tax=0)
    result = paired(header, truck, note, dict(truck, detail_description="00X 00002"))
    assert [r.commodity for r in result] == [2125, None, 2125]
    assert result[1].cargo_issue == "values" and result[1].cargo_source is None
    assert all(r.invoice_status == 0 for r in result)
    assert paired(header, dict(truck, invoice_status=2), dict(note, invoice_status=2))[0].commodity == 2125
    assert paired(header, truck, truck)[0].commodity is None
    assert paired(header, truck, note, note)[0].commodity is None
    for change in (dict(amount=1), dict(tax=1), dict(qty=1), dict(account="51131"),
                   dict(detail_description=route.replace("Test 1", "Test 10")),
                   dict(detail_description=route.replace("kho A", "kho Than"))):
        assert paired(header, truck, note | change)[0].commodity is None
    for change in (dict(detail_description="Kho A"), dict(detail_description="00X 00002 và hàng khác"),
                   dict(uom="Bịch"), dict(amount=-1), dict(invoice_status=1), GAS):
        assert paired(header, truck, truck | change, note)[0].commodity is None
    for title in ("Cước vận chuyển tàu Test 1", "Vận chuyển NPK tàu Test 1", header + " thay thế"):
        assert paired(title, truck, note)[0].commodity is None


def test_inferred_cargo_preserves_publication_and_ambiguous_movements():
    raw = []
    for doc, parts, status in ((1, KALY_BILL, 1), (2, COIL_BILL, 0)):
        n = len(parts)
        for fields in parts:
            raw.append(row(doc=doc, line=len(raw) + 1, header_description=SHIP, invoice_status=status,
                           gross=n * 108, subtotal=n * 100, vat=n * 8, **fields))
    before = pending_months(raw, 2026, 1, 1)[0]
    classified = classify(raw, COIL_CATALOGUE)
    after = pending_months(classified, 2026, 1, 1)[0]
    reconcile(classified, None, {"months": [after]})
    for mode in ("posted", "issued"):
        for key in ("net", "vat", "byCode", "docs", "lines", "tonQty", "invoiceStatuses"):
            assert before[mode][key] == after[mode][key]
        goods = after[mode]["audit"]["goods"]
        assert ("Tôn cuộn" in goods) == (mode == "posted")
        assert goods["KALY"]["tonBreakdown"]["ambiguous"] == 250.25
        assert goods["KALY"]["tonBreakdown"]["quay"] == 0
        assert goods["KALY"]["tonBreakdown"]["other"] == 300.75


def test_counts_amounts_and_actual_weights_are_conserved_without_disclosing_descriptions():
    raw = [row(doc=1, line=1, **PELLETS), row(doc=2, line=2, **MOORING),
           row(doc=3, line=3, header_description="Bốc xếp NPK"), row(doc=4, line=4, **CONT),
           row(doc=5, line=5, header_description="Private description", invoice_status=0)]
    def totals(lines):
        months = pending_months(lines, 2026, 1, 1)
        reconcile(lines, None, {"months": months})
        return months[0]
    old, new = totals(raw), totals(classify(raw, CATALOGUE))
    for mode in ("posted", "issued"):
        for key in ("net", "vat", "byCode", "docs", "lines", "tonQty", "invoiceStatuses"):
            assert new[mode][key] == old[mode][key]
        review = new[mode]["cargoReview"]
        goods = new[mode]["audit"]["goods"]
        assert review["alias"]["lines"] == 1 and review["service"]["lines"] == 1
        assert review["inferred"] == dict(lines=2, net=200, vat=16, tonQty=1.25)
        assert goods[SERVICE_GROUP]["tonQty"] is None and not goods[SERVICE_GROUP]["tonByUnit"]
        assert goods["Gỗ viên nén"]["tonByUnit"] == {"cl": 1.25}
        assert goods["NPK"]["tonBreakdown"]["quay"] == 1.25
        assert goods["Cont"]["tonQty"] is None
    assert new["posted"]["audit"]["goods"][""]["tonQty"] == 1.25
    assert "" not in new["issued"]["audit"]["goods"]
    assert "private" not in json.dumps(new).lower()
