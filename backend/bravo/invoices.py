"""Short-lived, redacted invoice pages for authenticated business administrators."""
from itertools import groupby
import math
import re

from .model import ACCOUNTS, CATEGORIES, dong, is_published
from .reconcile import _number


def _invoice_number(row):
    number = str(row.invoice_number).strip() if row.invoice_number is not None else ""
    # The source field is a number or an identifier, never a free-form description.
    return number if re.fullmatch(r"[A-Za-z0-9._/-]{1,50}", number) else None


def _detail(line, unit, number, classification, mismatch):
    # Explicit projection. Do not expose document IDs, references or invoice descriptions.
    code = line.invoice_status
    quantity = float(line.qty) if line.qty is not None else None
    if quantity is not None and not math.isfinite(quantity):
        raise ValueError("Số lượng không hợp lệ.")
    return dict(
        date=line.booked.strftime("%Y-%m-%d"), number=number, unit=unit,
        status=code if type(code) is int and 0 <= code <= 9999 else None,
        service=(line.service_name or "").strip() or None,
        category=CATEGORIES.get((line.category or "").strip()),
        cargo=line.cargo_name if classification not in ("unknown", "service") else None,
        classification=classification, reason=line.cargo_issue if classification == "unknown" else None,
        quantity=quantity,
        uom=(line.uom or "").strip() or None, net=dong(line.amount), vat=dong(line.tax),
        vat_mismatch=mismatch,
    )


def review_group(line):
    """Give each unresolved line one work queue. A missing quantity isn't zero."""
    if line["quantity"] == 0 and line["net"] == 0:
        return "vat_only" if line["vat"] else "zero"
    reason = line["reason"]
    if reason in {"adjustment", "values", "ambiguous"}:
        return reason
    if reason in {"unmatched", "no_description"}:
        return "unmatched"
    return "other"


def matching_lines(rows, *, mode, classification, number):
    """Use the same revenue scope as the aggregate, after full-document VAT checks."""
    wanted = _number(number)
    # SQL orders by document and line ID. Keep that order within a date, and
    # sort only the references, not a copy of every projected invoice line.
    ordered = sorted(rows, key=lambda row: row.booked, reverse=True)
    for _, group in groupby(ordered, key=lambda r: r.doc):
        lines = list(group)
        head = lines[0]
        if mode == "issued" and not is_published(head.invoice_status):
            continue
        identifier = _invoice_number(head)
        if wanted and wanted != _number(identifier):
            continue
        mismatch = sum(dong(r.tax) for r in lines) != dong(head.vat)
        for line in lines:
            unit = ACCOUNTS.get((line.account or "").strip())
            if not unit:
                continue
            named = line.commodity is not None and (line.cargo_name or "").strip()
            method = line.cargo_source or ("direct" if named else "unknown")
            if classification != "all" and classification != method:
                continue
            yield _detail(line, unit, identifier, method, mismatch)
