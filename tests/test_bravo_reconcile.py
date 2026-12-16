"""Synthetic Bravo and Excel data only. Exercise the public report path together."""
from datetime import date
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from scripts.bravo_revenue.model import report
from scripts.bravo_revenue.reconcile import reconcile


def line(key, *, month=1, amount=100, tax=8, **changes):
    subtotal, vat = changes.get("subtotal", amount), changes.get("vat", tax)
    values = dict(
        doc=f"private-doc-{key}", line=f"private-line-{key}", copies=1, booked=date(2030, month, 4),
        amount=amount, tax=tax, subtotal=subtotal, vat=vat, gross=subtotal + vat, invoice_status=1,
        invoice_number="private-invoice", account="51131", category="002", service="private-service",
        commodity="private-item", cargo_name=" Đá ", uom="TẤN ", qty=Decimal("2.25"),
        gross_weight=Decimal("2.25"), customer="private-customer",
    )
    return SimpleNamespace(**{**values, **changes})


def entry(gross=108, **changes):
    values = dict(month=1, unit="cl", sheet="T1", row=7, kind="main", gross=gross, net=100,
                  invoice=None, tons=2.25, warnings=[], itemsGross={"003": gross, "004": None},
                  serviceColumns=1, estimated=True, customer="private-customer")
    return {**values, **changes}


def check(rows, ledger):
    result = report(rows, {r.booked.month: {} for r in rows}, [], 2030)
    reconcile(rows, ledger, result)
    # A sheet location is useful to the operator. Raw row identifiers and
    # invoice numbers are not part of the aggregate report.
    assert "private-" not in json.dumps(result, ensure_ascii=False)
    return result["months"]


def test_unique_positive_gross_by_month_and_unit_does_not_rewrite_posted_values():
    rows = [line(1, invoice_number="000123"), line(2, account="51132"), line(3, month=2)]
    ledger = [entry(unit="c5", invoice="123"), entry(unit="bt", invoice="private-invoice"),
              entry(month=2, invoice="private-conflict")]
    first, second = check(rows, ledger)
    assert first["posted"]["byCode"] == {"002": {"cl": [100, 8], "bt": [100, 8]}}
    for mode in ("posted", "issued"):
        audit = first[mode]["audit"]
        assert (audit["matched"], audit["matchedNet"], audit["matchedGross"], audit["c5"]) == (2, 200, 216, 1)
        assert {(x["unit"], x["source"], x["target"], x["net"]) for x in audit["shifts"]} == {
            ("c5", "002", "003", 100), ("bt", "002", "003", 100)}
        assert second[mode]["audit"]["matched"] == 0


@pytest.mark.parametrize("rows, ledger", [
    ([line(1), line(2, invoice_status=0)], [entry()]),
    ([line(1)], [entry(), entry(unit="c5")]),
    ([line(1)], [entry(invoice="private-other")]),
    ([line(1)], [entry(unit="bt")]),
    ([line(1)], [entry(109)]),
    ([line(1, account="7111")], [entry(unit="other")]),
    ([line(1, amount=-100, tax=-8)], [entry(-108)]),
    ([line(1, amount=0, tax=0)], [entry(0)]),
    ([line(1, gross=109)], [entry(109)]),
])
def test_ambiguous_or_invalid_matches_rejected_before_issued_filter(rows, ledger):
    month, = check(rows, ledger)
    for mode in ("posted", "issued"):
        audit = month[mode]["audit"]
        assert audit["matched"] == 0 and not audit["shifts"]


@pytest.mark.parametrize("account, included, matched", [
    ("51181", 2, 1), ("51132", 2, 0), ("51133", 2, 0), ("99999", 1, 0)
])
def test_multiple_line_invoice_requires_one_eligible_unit(account, included, matched):
    first = line(1, subtotal=200, vat=16)
    second = line(2, doc=first.doc, subtotal=200, vat=16, account=account)
    month, = check([first, second], [entry(216)])
    audit = month["posted"]["audit"]
    assert audit["matched"] == matched
    assert audit["goods"]["Đá"]["net"] == 100 * included
    assert audit["goods"]["Đá"]["tonQty"] == 2.25 * included
    assert (audit["weights"], audit["weight"]) == (1, 2.25)
    assert audit["weightCompared"] == audit["weightEqual"] == matched


@pytest.mark.parametrize("row", [
    entry(itemsGross={"002": 108}), entry(itemsGross={"?": 108}),
    entry(itemsGross={"003": 107}), entry(itemsGross={"003": 81, "004": 27}),
    entry(warnings=["Chưa tách khoản mục."]),
])
def test_match_alone_cannot_justify_a_category_shift(row):
    month, = check([line(1)], [row])
    audit = month["issued"]["audit"]
    assert audit["matched"] == 1 and not audit["shifts"]


def test_goods_keep_unknowns_signed_tax_and_only_quantity_in_explicit_tons():
    rows = [
        line(1), line(2, amount=-10, tax=-1, qty=Decimal("-0.5"), invoice_status=6),
        line(3, amount=50, tax=4, qty=Decimal(99), uom="CONT", invoice_status=0),
        line(4, amount=0, tax=-3, uom="M3", commodity=None, cargo_name="private-unresolved"),
        line(5, amount=25, tax=2, cargo_name="Than", qty=None),
    ]
    month, = check(rows, None)
    assert "ledger" not in month
    posted, issued = (month[k]["audit"] for k in ("posted", "issued"))
    assert posted["goods"]["Đá"]["net"] == 140 and issued["goods"]["Đá"]["net"] == 90
    for audit in (posted, issued):
        assert audit["goods"]["Đá"]["tonQty"] == 1.75
        assert audit["goods"][""]["tonQty"] is None and audit["goods"][""]["vat"] == -3
        assert audit["goods"]["Than"]["tonQty"] is None
        assert (audit["vatOnlyCount"], audit["vatOnly"], audit["matched"]) == (1, -3, 0)


def test_no_imputation_for_missing_net_or_weight_and_no_fuzzy_weight_match():
    rows = [line(1), line(2, amount=110, gross_weight=None), line(3, amount=120)]
    ledger = [entry(tons=2.251), entry(118, net=None), entry(128, tons=0), entry(None, net=None)]
    month, = check(rows, ledger)
    audit, totals = month["posted"]["audit"], month["ledger"]
    assert (audit["matched"], audit["weightCompared"], audit["weightEqual"]) == (3, 1, 0)
    assert (totals["known"], totals["gross"]) == (3, 354)
    assert totals["units"]["cl"]["net"] is None and totals["units"]["cl"]["missing"] == 1


@pytest.mark.parametrize("field", ["lines", "net", "vat"])
def test_detects_divergence_from_the_base_report(field):
    rows = [line(1)]
    result = report(rows, {1: {}}, [], 2030)
    result["months"][0]["issued"][field] += 1
    with pytest.raises(ValueError, match="mặt hàng"):
        reconcile(rows, [], result)
