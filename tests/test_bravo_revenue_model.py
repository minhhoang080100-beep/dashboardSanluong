"""Synthetic revenue model checks. No SQL connection or report files required."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from scripts.bravo_revenue.model import report


def row(key, *, month=1, amount=100, tax=8, **changes):
    subtotal, vat = changes.get("subtotal", amount), changes.get("vat", tax)
    fields = dict(doc=f"doc-{key}", line=f"line-{key}", copies=1, booked=date(2030, month, 5),
                  subtotal=subtotal, vat=vat, gross=subtotal + (vat or 0), invoice_status=1,
                  account="51131", category="002", service="service-private",
                  commodity="cargo-private", uom="Tấn", qty=Decimal("2.25"),
                  amount=Decimal(amount), tax=Decimal(tax))
    return SimpleNamespace(**{**fields, **changes})


def monthly(*rows, c5=()):
    return report(rows, {1: {"net": 777}}, [{"month": 1, "c5Gross": list(c5)}], 2030)["months"][0]


def test_month_is_booking_date_not_document_order_and_reference_is_not_a_target():
    reference = {2: {"net": 20}, 1: {"net": 10}}
    m1, m2 = report([row(1, month=2, amount=60), row(2), row(3, month=2, amount=50)],
                    reference, [], 2030)["months"]
    assert [(m["month"], m["posted"]["net"], m["posted"]["docs"]) for m in (m1, m2)] == [
        (1, 100, 1), (2, 110, 2)]
    assert [m["ref"]["net"] for m in (m1, m2)] == [10, 20]


@pytest.mark.parametrize("reference,record", [
    ({}, row(1)), ({1: {}, 3: {}}, row(1)), ({1: {}, 2: {}}, row(1)),
    ({1: {}}, row(1, month=2)), ({1: {}}, row(1, booked=date(2029, 1, 5))),
    ({1: {}}, row(1, account="99999")),
])
def test_incomplete_or_wrong_reporting_period_cannot_pass_as_zero(reference, record):
    with pytest.raises(ValueError):
        report([record], reference, [], 2030)


def test_recognized_accounts_and_mixed_document_are_reconciled_before_filtering():
    data = monthly(row(1, account="51131 ", category=" 002 ", subtotal=130, vat=11),
                   row(2, doc="doc-1", account="99999", amount=30, tax=3, subtotal=130, vat=11),
                   row(3, account="51181"), row(4, account="51132"), row(5, account="51133"),
                   row(6, account="7111"), row(7, account="71181"), row(8, account="71182"),
                   row(9, account=None, amount=40))
    posted = data["posted"]
    assert (posted["docs"], posted["lines"], posted["net"], posted["vat"]) == (7, 7, 700, 56)
    assert posted["byCode"]["002"] == {
        "cl": [200, 16], "bt": [100, 8], "vp": [100, 8], "other": [300, 24]}
    assert data["excluded"] == {"99999": 30, "?": 40}
    assert posted["taxMismatch"] == 0


def test_issued_subset_keeps_signed_adjustments_and_excludes_unpublished_or_cancelled():
    data = monthly(*(row(i, invoice_status=i, amount=-100 if i == 6 else 100,
                         tax=-8 if i == 6 else 8) for i in range(10)))
    assert (data["posted"]["docs"], data["posted"]["net"]) == (10, 800)
    issued = data["issued"]
    assert (issued["docs"], issued["adjustments"], issued["net"], issued["vat"]) == (6, 2, 400, 32)
    assert set(issued["invoiceStatuses"]) == set("123678")
    assert issued["invoiceStatuses"]["6"] == dict(
        docs=1, lines=1, net=-100, vat=-8, missingNumbers=1, matchingReferences=0)


def test_status_by_document_only_counts_revenue_lines_and_never_exports_invoice_numbers():
    shared = dict(doc="d1", subtotal=250, vat=19, invoice_number="private-number", matching_reference=1)
    data = monthly(row(1, **shared), row(2, **shared),
                   row(3, **shared, amount=50, tax=4, account="1561"),
                   row(4, invoice_number="   ", matching_reference=1, tax=7, vat=8),
                   row(5, invoice_status=0, invoice_number="unpublished-number"),
                   row(6, invoice_status=None), row(7, invoice_status=12))
    assert data["issued"]["invoiceStatuses"] == {
        "1": dict(docs=2, lines=3, net=300, vat=23, missingNumbers=1, matchingReferences=1)}
    assert set(data["posted"]["invoiceStatuses"]) == {"0", "1", "12", "?"}
    assert data["posted"]["invoiceStatuses"]["0"]["missingNumbers"] == 0
    assert (data["posted"]["taxMismatch"], data["posted"]["vatDelta"]) == (2, 0)
    assert "private-number" not in json.dumps(data) and "unpublished-number" not in json.dumps(data)
    with pytest.raises(ValueError):
        monthly(row(1, **shared), row(2, **{**shared, "invoice_number": "other"}))


@pytest.mark.parametrize("records", [
    [row(1, doc=None)], [row(1, line=None)], [row(1, copies=2)], [row(1), row(1)],
    [row(1), row(2, line="line-1")], [row(1), row(2), row(3, doc="doc-1")],
    [row(1, subtotal=101)], [row(1, amount=Decimal("100.1"))], [row(1, vat=None)],
])
def test_invalid_or_duplicate_source_records_are_rejected(records):
    with pytest.raises(ValueError):
        monthly(*records)


@pytest.mark.parametrize("field,bad_value", [
    ("copies", 2), ("booked", date(2030, 1, 6)), ("invoice_status", 0),
    ("gross", 217), ("subtotal", 201), ("vat", 17),
])
def test_header_must_agree_on_every_line_before_account_filtering(field, bad_value):
    first = row(1, subtotal=200, vat=16)
    second = row(2, doc=first.doc, subtotal=200, vat=16, account="99999")
    setattr(second, field, bad_value)
    with pytest.raises(ValueError, match="không nhất quán"):
        monthly(first, second)


def test_tax_warning_is_per_document_and_preserves_the_sum_of_line_taxes():
    data = monthly(row(1, vat=17, subtotal=200), row(2, doc="doc-1", vat=17, subtotal=200))
    for mode in ("posted", "issued"):
        stats = data[mode]
        assert (stats["taxMismatch"], stats["vat"], stats["docs"], stats["lines"]) == (1, 16, 1, 2)


def test_c5_unique_gross_is_only_matched_within_the_same_month():
    diagnostics = [{"month": 2, "c5Gross": [108]}, {"month": 1, "c5Gross": [107]}]
    m1, m2 = report([row(1), row(2, month=2)], {1: {}, 2: {}}, diagnostics, 2030)["months"]
    assert m1["posted"]["byCode"] == {"002": {"cl": [100, 8]}}
    for mode in ("posted", "issued"):
        stats = m2[mode]
        assert (stats["candidates"], stats["candidateNet"], stats["net"]) == (1, 100, 100)
        assert stats["byCode"] == {"002": {"c5": [100, 8]}}


@pytest.mark.parametrize("records,amounts", [
    ([row(1), row(2)], [108]),
    ([row(1)], [108, 108]),
    ([row(1, account="51132")], [108]),
    ([row(1, amount=-100, tax=-8)], [-108]),
    ([row(1, amount=0, tax=0)], [0]),
    ([row(1, subtotal=200, gross=216, vat=16),
      row(2, doc="doc-1", account="99999", subtotal=200, gross=216, vat=16)], [216]),
    ([row(1, subtotal=200, gross=216, vat=16),
      row(2, doc="doc-1", account="51133", subtotal=200, gross=216, vat=16)], [216]),
])
def test_c5_rejects_ambiguous_nonpositive_or_out_of_scope_matches(records, amounts):
    data = monthly(*records, c5=amounts)
    for mode in ("posted", "issued"):
        assert data[mode]["candidates"] == data[mode]["candidateNet"] == 0
        assert "c5" not in data[mode]["byCode"]["002"]


def test_unmapped_rows_and_repeated_service_quantities_are_flagged_without_dropping_revenue():
    data = monthly(row(1, subtotal=200, vat=16, category=None),
                   row(2, doc="doc-1", subtotal=200, vat=16, service="second-service"),
                   row(3, commodity=None, category="unmapped-private", uom="Cont"))
    posted = data["posted"]
    assert (posted["unknown"], posted["unmapped"], posted["mapped"], posted["nonzero"]) == (2, 2, 2, 3)
    assert (posted["repeatTons"], posted["tonQty"], posted["net"]) == (1, 4.5, 300)
    assert posted["byCode"]["?"]["cl"] == [200, 16]
    payload = json.dumps(data, allow_nan=False)
    for value in ("doc-1", "line-1", "service-private", "cargo-private", "unmapped-private", "c5Gross"):
        assert value not in payload
