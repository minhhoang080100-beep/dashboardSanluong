"""Short-lived, redacted invoice pages for authenticated business administrators."""
from itertools import groupby
import hashlib
import json
import math
import re

from .model import ACCOUNTS, CATEGORIES, dong, is_published
from .reconcile import _number


def _invoice_number(row):
    number = str(row.invoice_number).strip() if row.invoice_number is not None else ""
    # The source field is a number or an identifier, never a free-form description.
    return number if re.fullmatch(r"[A-Za-z0-9._/-]{1,50}", number) else None


def line_key(row):
    """Same full key as the specification ledger. Only its display prefix goes into searches."""
    if row.doc is None or row.line is None:
        raise ValueError("Thiếu định danh dòng hóa đơn.")
    values = ["Bravo-HD", row.booked.year, str(row.doc), str(row.line)]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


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


def matching_lines(rows, *, mode, classification, number, service_ids=()):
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
        for ordinal, line in enumerate(lines, start=1):
            unit = ACCOUNTS.get((line.account or "").strip())
            if not unit or (service_ids and line.service not in service_ids):
                continue
            named = line.commodity is not None and (line.cargo_name or "").strip()
            method = line.cargo_source or ("direct" if named else "unknown")
            if classification != "all" and classification != method:
                continue
            detail = _detail(line, unit, identifier, method, mismatch)
            detail.update(service_id=line.service, ordinal=ordinal, line_ref=line_key(line)[:12].upper())
            yield detail
