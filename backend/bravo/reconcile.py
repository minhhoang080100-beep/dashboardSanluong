"""Trace the two independent sources without adjusting posted amounts.

An Excel row is not an invoice identifier. A one-to-one amount match is
evidence to review and never an instruction to move revenue or tonnage.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import groupby

from .model import ACCOUNTS, CATEGORIES, dong, is_published
from .cargo import SERVICE_GROUP
from . import tonnage


def _unit(unit):
    return "cl" if unit == "c5" else unit


def _number(number):
    value = str(number or "").strip()
    return (value.lstrip("0") or "0") if value.isdecimal() else value


def _bill(lines):
    h = lines[0]
    accounts = [ACCOUNTS.get((r.account or "").strip()) for r in lines]
    included = [r for r, a in zip(lines, accounts) if a]
    if not included:
        return None
    total = dong(h.gross)
    net = sum(dong(r.amount) for r in included)
    vat = sum(dong(r.tax) for r in included)
    unit = accounts[0] if len(set(accounts)) == 1 else None
    if unit == "other" or total != net + vat:
        unit = None
    return dict(lines=included, header=h, unit=unit, gross=total, net=net, vat=vat,
                issued=is_published(h.invoice_status),
                number=_number(getattr(h, "invoice_number", None)))


def _index(entries):
    result = defaultdict(list)
    for r in entries:
        if r["unit"] and r["gross"] is not None and r["gross"] > 0:
            result[_unit(r["unit"]), r["gross"]].append(r)
    return result


def match_bills(bills, ledger):
    """Use the complete population on both sides, before any status filter."""
    by_amount, by_ledger = _index(bills), _index(ledger)
    result = {}
    for key, docs in by_amount.items():
        entries = by_ledger.get(key, [])
        if len(docs) != 1 or len(entries) != 1:
            continue
        doc, row = docs[0], entries[0]
        number = _number(row.get("invoice"))
        if number and doc["number"] and number != doc["number"]:
            continue
        result[doc["header"].doc] = row
    return result


def _target(row):
    """Only the full gross in a single source column can suggest a category."""
    values = {k: v for k, v in (row.get("itemsGross") or {}).items() if v}
    if len(values) == 1 and row.get("serviceColumns", 1) == 1 and not row.get("warnings"):
        code, amount = next(iter(values.items()))
        if code in CATEGORIES and amount == row["gross"]:
            return code
    return None


def _goods(lines, goods):
    for r in lines:
        name = (getattr(r, "cargo_name", None) or "").strip() if r.commodity is not None else ""
        if getattr(r, "cargo_source", None) == "service":
            name = SERVICE_GROUP
        if name not in goods:
            goods[name] = dict(lines=0, net=0, vat=0, tonQty=None, tonByUnit={},
                               tonBreakdown=tonnage.empty_breakdown())
        group = goods[name]
        group["lines"] += 1
        group["net"] += dong(r.amount)
        group["vat"] += dong(r.tax)
        if tonnage.normalize_unit(r.uom) == "tấn" and r.qty is not None:
            qty = Decimal(str(r.qty))
            group["tonQty"] = (group["tonQty"] or Decimal(0)) + qty
            # Use each service line's account, including mixed-unit invoices.
            unit = ACCOUNTS[r.account.strip()]
            totals = group["tonByUnit"]
            totals[unit] = totals.get(unit, Decimal(0)) + qty


def _summarize(bills, matches):
    goods, shifts, diagnostics = {}, {}, Counter()
    for bill in bills:
        h = bill["header"]
        _goods(bill["lines"], goods)
        tonnage.allocate(bill, goods)
        for line in bill["lines"]:
            if getattr(line, "canteen", False) and (line.category or "").strip() == "008":
                diagnostics["rentNet"] += dong(line.amount)
                diagnostics["rentVat"] += dong(line.tax)
        if not bill["net"] and bill["vat"]:
            diagnostics["vatOnlyCount"] += 1
            diagnostics["vatOnly"] += bill["vat"]
        weight = getattr(h, "gross_weight", None)
        if weight:
            diagnostics["weights"] += 1
            diagnostics["weight"] += weight
        row = matches.get(h.doc)
        if row is None:
            continue
        diagnostics["matched"] += 1
        diagnostics["matchedNet"] += bill["net"]
        diagnostics["matchedGross"] += bill["gross"]
        if row["unit"] == "c5":
            diagnostics["c5"] += 1
        if weight and row.get("tons") is not None and row["tons"] > 0:
            diagnostics["weightCompared"] += 1
            if Decimal(str(weight)) == Decimal(str(row["tons"])):
                diagnostics["weightEqual"] += 1
        target = _target(row)
        if not target:
            continue
        for r in bill["lines"]:
            code = (r.category or "").strip()
            if code in CATEGORIES and code != target and r.amount:
                key = (row["unit"], code, target)
                shift = shifts.setdefault(key, dict(unit=key[0], source=code, target=target,
                                                    net=0, lines=0, sheet=row["sheet"], row=row["row"]))
                shift["net"] += dong(r.amount)
                shift["lines"] += 1

    tonnage.finish(goods)
    for item in goods.values():
        item["tonByUnit"] = {k: float(v) for k, v in item["tonByUnit"].items()}
        if item["tonQty"] is not None:
            item["tonQty"] = float(item["tonQty"])
    for key in ("matched", "matchedNet", "matchedGross", "c5", "weights", "rentNet", "rentVat",
                "weightCompared", "weightEqual", "vatOnlyCount", "vatOnly"):
        diagnostics.setdefault(key, 0)
    diagnostics["weight"] = float(diagnostics["weight"]) if diagnostics["weights"] else None
    return dict(goods=goods, shifts=list(shifts.values()), **diagnostics)


def _ledger_totals(rows):
    values = [r["gross"] for r in rows if r["gross"] is not None]
    gross = sum(values) if values else None
    issues = []
    for r in rows:
        if r.get("warnings"):
            issues.append([r["unit"], r["sheet"], r["row"], " · ".join(r["warnings"])])
    units = {}
    for unit in ("cl", "c5", "bt", "vp"):
        group = [r for r in rows if r["unit"] == unit]
        if not group:
            continue
        amounts = [r["net"] for r in group if r["net"] is not None]
        unknown = sum(1 for r in group if r["net"] is None
                      and (r["gross"] or any((r.get("itemsGross") or {}).values())))
        # Empty template rows with a cached SUM of 0 have no revenue to add.
        # A wholly blank group without any monetary value remains unknown.
        explicit_zero = any(r["gross"] == 0 for r in group)
        units[unit] = dict(
            lines=len(group), missing=unknown,
            estimated=any(r.get("estimated") for r in group),
            net=sum(amounts) if (amounts or explicit_zero) and not unknown else None,
        )
    return dict(count=len(rows), known=len(values), gross=gross, units=units, issues=issues,
                nonzero=sum(bool(x) for x in values),
                numbered=sum(bool(r.get("invoice")) for r in rows if r["gross"]))


def reconcile(rows, ledger, result):
    """Attach independent checks after the base report has checked all keys."""
    groups = defaultdict(list)
    for _, parts in groupby(rows, key=lambda r: r.doc):
        bill = _bill(list(parts))
        if bill:
            groups[bill["header"].booked.month].append(bill)
    for month in result["months"] + result.get("provisional", []):
        m = month["month"]
        bills = groups[m]
        entries = [r for r in ledger if r["month"] == m] if ledger is not None else []
        if "ref" in month and ledger is not None:
            month["ledger"] = _ledger_totals(entries)
        matches = match_bills(bills, entries)
        for mode in ("posted", "issued"):
            chosen = bills if mode == "posted" else [b for b in bills if b["issued"]]
            stats = month[mode]
            extra = _summarize(chosen, matches)
            for field in ("lines", "net", "vat"):
                if sum(g[field] for g in extra["goods"].values()) != stats[field]:
                    raise ValueError(f"Tổng theo mặt hàng tháng {m} không khớp nguồn Bravo.")
            stats["audit"] = extra
