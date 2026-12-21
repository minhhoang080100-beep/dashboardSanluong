"""Line-specific commercial classifications. Bravo and the original totals stay read-only."""
from collections import defaultdict
from decimal import Decimal
from math import isclose

if __package__:
    from .bravo.invoices import _invoice_number, line_key, review_group
    from .bravo.model import ACCOUNTS, dong, is_published
    from .bravo.reconcile import _number
    from .bravo.suggestions import suggestions
    from .bravo.tonnage import normalize_unit
    from .business_data import report_digest
    from .business_goods import BAG, BULK, CONFIRM_CHOICES, MISSING, OTHER, PENDING, classify_goods
    from .control_store import ControlError, require_scope, _iso
else:
    from bravo.invoices import _invoice_number, line_key, review_group
    from bravo.model import ACCOUNTS, dong, is_published
    from bravo.reconcile import _number
    from bravo.suggestions import suggestions
    from bravo.tonnage import normalize_unit
    from business_data import report_digest
    from business_goods import BAG, BULK, CONFIRM_CHOICES, MISSING, OTHER, PENDING, classify_goods
    from control_store import ControlError, require_scope, _iso


# Explicit choices only. A note by itself never moves revenue out of review.
_FERTILIZER = {
    "bulk": ("Rời", BULK, "Phân bón rời"),
    **{key: (name, BAG, "Phân bón") for key, name in (
        ("bag20", "Bao 20 kg"), ("bag25", "Bao 25 kg"), ("bag50", "Bao 50 kg"),
        ("jumbo", "Bao Jumbo"), ("sling", "Bao Sling / Siling"), ("packet", "Bịch"),
        ("bag", "Bao khác hoặc chưa rõ trọng lượng"),
    )},
}
_NOTE = "Ghi thêm thông tin, vẫn chờ xác nhận"
_RESET = "Đưa về chờ xác nhận"
_OTHER = {"other": ("Mặt hàng khác", OTHER, "Mặt hàng khác")}


def choices(source):
    if source == "":
        return CONFIRM_CHOICES
    group, kind = classify_goods(source)
    if group != PENDING:
        return {}
    if kind == "Phân bón chưa rõ quy cách":
        return _FERTILIZER
    if kind == "Sulfate":
        # A generic chemical name does not establish use as a fertilizer or its packaging.
        return {**{key: (f"Phân bón · {label}", group, cargo)
                   for key, (label, group, cargo) in _FERTILIZER.items()}, **_OTHER}
    if kind in ("Sodium Sulfate", "Dây Sling"):
        return _OTHER
    if kind == "Quặng":
        return {"iron": ("Quặng sắt", BULK, "Quặng sắt")}
    if kind.startswith("Đá"):
        return {"white": ("Đá trắng", BULK, "Đá trắng")}
    if kind == "Gỗ":
        return {"log": ("Gỗ tròn", OTHER, "Gỗ tròn"), "bundle": ("Gỗ kiện", OTHER, "Gỗ kiện"),
                "pellets": ("Gỗ viên nén", BULK, "Gỗ viên nén")}
    return {}


def editor(user):
    return user.get("role") == "admin" or (
        user.get("role") in ("manager", "viewer") and user.get("business_spec_editor") is True)


def require_editor(user):
    require_scope(user, "all")
    if not editor(user):
        raise ControlError(403, "GOODS_SPEC_FORBIDDEN", "Bạn chưa có quyền bổ sung quy cách mặt hàng.")
    return user


def _pending(rows):
    ordinal, previous = 0, None
    for r in rows:
        # SQL orders all active lines by document then line, before any report filters.
        ordinal = ordinal + 1 if previous == r.doc else 1
        previous = r.doc
        source = (r.cargo_name or "").strip() if r.commodity is not None else ""
        unit = ACCOUNTS.get((r.account or "").strip())
        if (not unit or getattr(r, "cargo_source", None) == "service"
                or classify_goods(source)[0] not in (PENDING, MISSING)):
            continue
        key = line_key(r)
        qty = str(Decimal(str(r.qty))) if r.qty is not None else None
        uom = (r.uom or "").strip()
        # Keep the original fingerprint so existing entries and snapshots remain usable.
        # Only 1 and 2 are the same issued invoice before and after payment.
        fields = [
            key, r.booked.isoformat(), str(getattr(r, "invoice_number", None)), r.invoice_status,
            r.account, r.category, str(r.service), r.service_name, str(r.commodity), source,
            getattr(r, "cargo_source", None), qty, uom, dong(r.amount), dong(r.tax),
        ]
        if not source:
            fields.extend([getattr(r, "cargo_issue", None), getattr(r, "review_evidence", None)])
        fingerprint = report_digest(fields)
        payment_peer = None
        if type(r.invoice_status) is int and r.invoice_status in (1, 2):
            fields[3] = 2 if r.invoice_status == 1 else 1
            payment_peer = report_digest(fields)
        yield r, dict(line_key=key, fingerprint=fingerprint, payment_peer=payment_peer, ordinal=ordinal, source=source,
                      year=r.booked.year, month=r.booked.month, issued=is_published(r.invoice_status),
                      net=dong(r.amount), vat=dong(r.tax), tons=qty if normalize_unit(uom) == "tấn" else None)


def build_index(rows):
    """Only fingerprints and known tonne counts go into the private aggregate."""
    return _index(_pending(rows))


def _index(pending):
    index = {}
    for _, item in pending:
        block = index.setdefault(str(item["month"]), {}).setdefault(item["source"], {"keys": [], "tons": [0, 0]})
        block["keys"].append(item["fingerprint"])
        if item["payment_peer"]:
            block.setdefault("payment_keys", []).append(item["payment_peer"])
        if item["tons"] is not None:
            block["tons"][0] += 1
            block["tons"][1] += int(item["issued"])
    return index


def _latest(db, year):
    rows = db.execute("""
        SELECT * FROM business_goods_specs WHERE id IN (
            SELECT max(id) FROM business_goods_specs WHERE year=? GROUP BY line_key
        ) ORDER BY id
    """, (year,))
    return {r["line_key"]: r for r in rows}


def _revision(latest):
    return report_digest([r["id"] for r in latest.values()])


def _conflict():
    raise ControlError(409, "GOODS_SPEC_CHANGED",
                       "Thông tin mặt hàng đã thay đổi. Tải lại báo cáo và kiểm tra dòng trước khi lưu.")


def _split(source, original, items, count):
    # Subtract only verified lines, once, and preserve a missing tonne value vs a real zero.
    rest = {k: original[k] for k in ("lines", "net", "vat")}
    tons = Decimal(str(original["tonQty"] or 0))
    buckets = {}
    for item in items:
        _, group, kind = choices(source)[item["option"]]
        part = buckets.setdefault((group, kind), dict(group=group, type=kind, lines=0, net=0, vat=0, tonQty=None))
        for key, value in (("lines", 1), ("net", item["net"]), ("vat", item["vat"])):
            part[key] += value
            rest[key] -= value
        if item["tons"] is not None:
            quantity = Decimal(item["tons"])
            count -= 1
            tons -= quantity
            part["tonQty"] = (part["tonQty"] or Decimal(0)) + quantity
    if (not 0 <= count <= rest["lines"] or (not rest["lines"] and (rest["net"] or rest["vat"]))
            or (not count and not isclose(float(tons), 0, abs_tol=1e-7))):
        _conflict()
    if rest["lines"]:
        group, kind = classify_goods(source)
        buckets[group, kind] = dict(**rest, group=group, type=kind, tonQty=tons if count else None)
    return [dict(part, tonQty=None if part["tonQty"] is None else float(part["tonQty"]))
            for part in buckets.values()]


def project(store, report):
    """Add only aggregate splits to the public projection. No SQL Server read or source mutation."""
    public = dict(report)
    index = public.pop("spec_index", {})
    with store._db() as db:
        latest = _latest(db, report["year"])
    revision = _revision(latest)
    if not latest or not index:
        return public, revision
    verified = {key for names in index.values() for block in names.values()
                for key in (*block["keys"], *block.get("payment_keys", ()))}
    active = defaultdict(list)
    for item in latest.values():
        if item["fingerprint"] not in verified or item["option"] not in choices(item["source"]):
            continue
        for mode in (("posted", "issued") if item["issued"] else ("posted",)):
            active[item["month"], mode, item["source"]].append(item)
    public["months"] = []
    for m in report["months"]:
        copy = dict(m)
        for i, mode in enumerate(("posted", "issued")):
            parts = {}
            for name, block in index.get(str(m["month"]), {}).items():
                items = active.get((m["month"], mode, name))
                if items:
                    parts[name] = _split(name, m[mode]["audit"]["goods"][name], items, block["tons"][i])
            if parts:
                copy[mode] = dict(m[mode], goods_splits=parts)
        public["months"].append(copy)
    return public, revision


def confirmation_ready(report):
    """Legacy snapshots without blank-item membership can still edit named goods."""
    index = report.get("spec_index")
    return index is not None and all(
        not m["posted"]["audit"]["goods"].get("", {}).get("lines") or "" in index.get(str(m["month"]), {})
        for m in report["months"])


def verified_rows(report, rows, month, mode, *, queue="spec"):
    # Recheck identities even if two equal-value invoices have been swapped.
    missing = queue == "missing"
    if "spec_index" not in report or (missing and not confirmation_ready(report)):
        raise ControlError(409, "GOODS_INDEX_MISSING",
                           "Cần cập nhật báo cáo từ Bravo trước khi bổ sung quy cách.")
    index = {m: block for m, block in report["spec_index"].items() if not month or int(m) == month}
    pending = [(r, item) for r, item in _pending(rows)
               if item["source"] or missing or "" in index.get(str(item["month"]), {})]
    current = _index(pending)
    # Snapshots written before the payment fix retain only exact fingerprints.
    for m, names in current.items():
        for name, block in names.items():
            if "payment_keys" not in index.get(m, {}).get(name, {}):
                block.pop("payment_keys", None)
    if current != index:
        _conflict()
    hints = suggestions(rows) if missing else {}
    result = []
    for r, item in pending:
        if (item["source"] == "") != missing or (mode == "issued" and not item["issued"]):
            continue
        if missing:
            item["review_group"] = review_group(dict(quantity=r.qty, net=item["net"], vat=item["vat"],
                                                      reason=getattr(r, "cargo_issue", None)))
            item["suggestion"] = hints.get(item["line_key"])
        result.append((r, item))
    return result


def _matches(entry, item):
    return entry["fingerprint"] in (item["fingerprint"], item["payment_peer"])


def _event(entry, item):
    kind = choices(entry["source"]).get(entry["option"])
    return dict(label=kind[0] if kind else (_NOTE if entry["option"] == "note" else _RESET),
                note=entry["note"], by=entry["created_by_name"], at=_iso(entry["created_at"]),
                previous_source=not _matches(entry, item))


def page(store, user, year, rows, body, size, expected=None):
    wanted = _number(body.number)
    entries, total, options = [], 0, {}
    net = vat = 0
    missing = body.queue == "missing"
    ordered = sorted(rows, key=lambda pair: pair[0].booked, reverse=True)
    if missing:
        ordered.sort(key=lambda pair: -abs(pair[1]["net"]))
    with store._db() as db:
        db.execute("BEGIN")
        require_editor(store._actor(db, user))
        latest = _latest(db, year)
        revision = _revision(latest)
        if expected is not None and expected != revision:
            _conflict()
        for r, item in ordered:
            name = item["source"]
            if body.source and body.source != name:
                continue
            number = _invoice_number(r)
            if wanted and _number(number) != wanted:
                continue
            key = item["line_key"]
            if missing:
                group = body.review_group
                if ((body.service_ids and r.service not in body.service_ids)
                        or (body.line_ref and not key.startswith(body.line_ref.lower()))
                        or (group == "suggested" and not item["suggestion"])
                        or (group not in ("all", "suggested") and group != item["review_group"])):
                    continue
            entry = latest.get(key)
            changed = entry is not None and not _matches(entry, item)
            option = entry["option"] if entry and not changed else ""
            available = choices(name)
            resolved = option in available
            if ((body.state == "pending" and resolved) or (body.state == "done" and not resolved)
                    or (body.state == "noted" and option != "note")):
                continue
            total += 1
            net += item["net"]
            vat += item["vat"]
            if not (body.page - 1) * size < total <= body.page * size:
                continue
            options[name] = [dict(code=k, label=v[0], group=v[1], type=v[2]) for k, v in available.items()]
            history = [_event(e, item) for e in db.execute(
                """SELECT * FROM business_goods_specs WHERE year=? AND line_key=? ORDER BY id DESC LIMIT 5""",
                (year, key))]
            document, serial = getattr(r, "spec_document", None) or (None, None)
            entries.append(dict(
                key=key, version=entry["id"] if entry else 0, source=name, number=number,
                document_number=document, document_serial=serial, ordinal=item["ordinal"],
                date=r.booked.strftime("%Y-%m-%d"), unit=ACCOUNTS[r.account.strip()],
                service=(r.service_name or "").strip(), quantity=float(r.qty) if r.qty is not None else None,
                uom=(r.uom or "").strip(), net=item["net"], history=history,
                option=option if resolved or option == "note" else "", changed=changed,
            ))
            if missing:
                entries[-1].update(fingerprint=item["fingerprint"], service_id=r.service, vat=item["vat"],
                                   suggestion=item["suggestion"], review_group=item["review_group"])
    return dict(page=body.page, pages=(total + size - 1) // size, total=total, net=net, vat=vat,
                lines=entries, options=options, spec_revision=revision)


def save(store, user, year, rows, body):
    selected = {item.key: item.version for item in body.selection}
    targets = [item for _, item in rows if item["line_key"] in selected]
    if len(targets) != len(body.selection) or len({item["source"] for item in targets}) != 1:
        _conflict()
    source = targets[0]["source"]
    note = body.note.strip()
    if not source:
        if (len(targets) != 1 or not body.view or body.view.queue != "missing"
                or body.selection[0].fingerprint != targets[0]["fingerprint"]):
            _conflict()
        if not note:
            raise ControlError(422, "MISSING_GOODS_REASON", "Ghi căn cứ trước khi lưu xác nhận mặt hàng.")
        if targets[0]["review_group"] in ("zero", "vat_only") and body.option not in ("note", "reset"):
            raise ControlError(422, "NOTE_ONLY", "Dòng bằng 0 hoặc chỉ có VAT chỉ được ghi chú.")
    if body.option not in (*choices(source), "reset", "note") or not note.isprintable() or (
            body.option == "note" and not note):
        raise ControlError(422, "INVALID_GOODS_SPEC", "Chọn quy cách phù hợp hoặc ghi rõ thông tin cần bổ sung.")
    with store._db(write=True) as db:
        actor = require_editor(store._actor(db, user))
        latest = _latest(db, year)
        for item in targets:
            key = item["line_key"]
            previous = latest.get(key)
            if (previous["id"] if previous else 0) != selected[key]:
                _conflict()
            if (not source and body.option == "note" and previous and _matches(previous, item)
                    and previous["option"] in choices(source)):
                _conflict()
            if body.option == "reset" and (not previous or previous["option"] == "reset"
                                          or not _matches(previous, item)):
                _conflict()
            db.execute("""
                INSERT INTO business_goods_specs (
                    year, month, line_key, fingerprint, source, issued, net, vat, tons, option, note,
                    created_by, created_by_name, created_at
                ) VALUES (
                    :year, :month, :line_key, :fingerprint, :source, :issued, :net, :vat, :tons, :option, :note,
                    :actor, :name, :now
                )
            """, dict(item, option=body.option, note=note, actor=actor["id"],
                      name=actor["display_name"], now=store.clock()))
    return len(targets)
