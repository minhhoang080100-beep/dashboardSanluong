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
    assert resolve({**CONT, "uom": "Cont 40"}).commodity is None
    assert resolve({**CONT, "service": 1163, "service_name": CONTAINER_MOVES[1163],
                    "uom": "Cont 20"}).commodity is None
    assert resolve({**CONT, "detail_description": "Bốc xếp Than"}).commodity is None


def test_service_only_requires_consistent_id_title_category_and_non_tonne_unit():
    assert resolve(MOORING).cargo_name == SERVICE_GROUP
    for fields in ({"category": "002"}, {"service": 1}, {"service_name": "Buộc dây khác"},
                   {"uom": "Tấn"}, {"uom": None}, {"group_id": 999}):
        assert resolve({**MOORING, **fields}).cargo_source is None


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
