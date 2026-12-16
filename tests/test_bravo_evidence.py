"""Synthetic presentation checks with no access to SQL or business files."""
from copy import deepcopy

import pytest

from scripts.bravo_revenue.evidence import _checks, _terms
from scripts.bravo_revenue.reconcile import _ledger_totals, _target


def test_only_literal_thousand_dong_formula_terms_are_used():
    assert _terms("=16+7.001-2.02") == (16000, 7001, -2020)
    for invalid in (None, 5, "=SUM(A1:B2)", "=C16+1", "=10.0001", "=10+1*2"):
        assert _terms(invalid) == ()


def inputs():
    cells = {m: dict(C7=None, C16=None, F7=None, D7=None) for m in range(6, 11)}
    cells[6]["C16"] = "=20+45.125"
    cells[7]["F7"] = "=22"
    cells[8].update(C16="=60-7", D7="=14+12+4.123")
    months = {m: dict(posted=dict(net=100, vat=10, audit=dict(vatOnly=0, rentNet=0, rentVat=0)))
              for m in cells}
    months[7]["posted"]["audit"].update(rentNet=33000, rentVat=3300)
    months[8]["posted"]["audit"]["rentNet"] = 59985
    months[9]["posted"]["audit"]["vatOnly"] = -123
    months[10]["posted"]["audit"]["vatOnly"] = 123
    rows = [
        dict(month=8, unit="vp", net=45125, sheet="Office", row=10),
        dict(month=8, unit="cl", gross=4123, net=None, itemsGross={}, sheet="T8", row=55),
        dict(month=7, unit="bt", gross=315000, vat=21999, kind="main", sheet="Main"),
        dict(month=7, unit="bt", gross=15000, vat=981, kind="other", sheet="Other"),
    ]
    return cells, rows, months


def test_evidence_is_separate_from_actuals_and_preserves_signs():
    cells, rows, months = inputs()
    original = deepcopy(months)
    _checks(cells, rows, months, "posted")
    changes = [[e["amount"] for e in m["posted"]["audit"].pop("evidence")] for m in months.values()]
    assert changes == [[-45125], [981, 33000, 3300], [-4123, 6985], [-123], [123]]
    assert months == original


def test_altered_formulas_and_ambiguous_rows_do_not_generate_evidence():
    cells, rows, months = inputs()
    rows.append(rows[0])
    rows[1]["itemsGross"] = {"001": 4123}
    cells[7]["F7"] = "=21+1"
    months[10]["posted"]["audit"]["vatOnly"] = 124
    _checks(cells, rows, months, "posted")
    assert all(not m["posted"]["audit"]["evidence"] for m in months.values())


@pytest.mark.parametrize("value,expected", [(None, None), (0, 0), (50, None)])
def test_template_zero_is_not_a_blank_or_missing_allocation(value, expected):
    row = dict(unit="vp", gross=value, net=None)
    assert _ledger_totals([row])["units"]["vp"]["net"] == expected


def test_multi_column_invoice_does_not_suggest_a_single_category():
    assert _target(dict(itemsGross={"002": 800}, gross=800, serviceColumns=2)) is None
