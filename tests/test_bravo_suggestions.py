"""Evidence is per document and cannot classify a line by itself."""
from datetime import date
from itertools import chain
from types import SimpleNamespace

import pytest

from backend.bravo.invoices import line_key
from backend.bravo.suggestions import suggestions
from backend.business_goods import CONFIRM_CHOICES, MISSING, PENDING, classify_goods


def bill(doc, *, direct=True, **changes):
    lines = []
    for i, (service, name) in enumerate([(928, "Hàng thông qua Cảng"), (1806, "Phí đảm bảo ANTT")]):
        row = dict(doc=doc, line=i + 1, booked=date(2026, 2, 8), copies=1, invoice_status=1,
                   service=service, service_name=name, account="51131", category="012", uom="Tấn",
                   qty=135, amount=2000, tax=160, cargo_name="GAS" if direct else "",
                   commodity=51 if direct else None, cargo_source=None, cargo_issue=None if direct else "unmatched")
        if i:
            row.update(changes)
        lines.append(SimpleNamespace(**row))
    return lines


def evidence(count=3):
    return list(chain.from_iterable(bill(i) for i in range(count)))


def test_suggestion_requires_three_independent_bills_and_never_assigns():
    rows = bill(10, direct=False)
    assert not suggestions(evidence(2) + rows)
    assert not suggestions(evidence(2) + bill(0) + rows)
    assert not suggestions(evidence(2) + bill(5, cargo_source="inferred") + rows)
    assert not suggestions(evidence() + bill(5, cargo_name="Ngô") + rows)
    hints = suggestions(evidence() + rows)
    assert set(hints) == {line_key(r) for r in rows}
    for row in rows:
        hint = hints[line_key(row)]
        assert hint["label"] == "GAS" and hint["code"] == "liquid"
        assert "3 chứng từ" in hint["reason"] and "928 + 1806" in hint["reason"]
        assert not row.cargo_name and row.commodity is None


@pytest.mark.parametrize("changes", [
    dict(account="51132"), dict(category="009"), dict(uom="Chuyến"), dict(service_name="Tên mới"),
    dict(qty=134), dict(qty=None), dict(amount=-1), dict(invoice_status=3), dict(invoice_status=0),
    dict(copies=2), dict(cargo_issue="ambiguous"), dict(cargo_issue="unrecognized_code"),
    dict(service=900), dict(service=None), dict(cargo_source="inferred"),
])
def test_rejects_entire_bill_for_changed_service_or_uncertain_line(changes):
    assert not suggestions(evidence() + bill(5, direct=False, **changes))


def test_freight_needs_the_companion_and_only_suggests_positive_lines():
    def freight(doc, direct):
        row, note = bill(doc, direct=direct)
        for line in (row, note):
            line.account, line.category = "51181", "009"
        row.service, row.service_name = 2343, "Cước vận chuyển"
        row.cargo_name = "Tôn cuộn" if direct else ""
        note.service, note.service_name, note.uom = 1619, "", ""
        note.qty = note.amount = note.tax = 0
        note.cargo_issue, note.commodity, note.cargo_name = "values", None, ""
        return row, note

    controls = list(chain.from_iterable(freight(i, True) for i in range(3)))
    row, note = freight(4, False)
    assert not suggestions([*controls, row])
    assert list(suggestions([*controls, row, note])) == [line_key(row)]
    note.amount = 1
    assert not suggestions([*controls, row, note])


def test_explicit_menu_matches_business_taxonomy():
    for code, (label, group, kind) in CONFIRM_CHOICES.items():
        assert len(code) <= 32 and group not in (PENDING, MISSING)
        assert classify_goods(label) == (group, kind)
