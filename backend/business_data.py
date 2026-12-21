"""Validate native Bravo aggregates and the separate offline review format.

The offline exporter uses the same checks without importing the web stack.
Only the snapshot contract is accepted, never source rows or credentials.
"""
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re

if __package__:
    from .bravo.cargo import SERVICE_GROUP
    from .bravo.model import PUBLISHED
else:
    from bravo.cargo import SERVICE_GROUP
    from bravo.model import PUBLISHED


DEFAULT_PATH = Path(__file__).resolve().parent / ".data" / "business-report.json"
TIME_FORMAT = "%H:%M ngày %d/%m/%Y"
MAX_BYTES = 4 * 1024 * 1024
UNITS = {"cl", "bt", "vp", "c5"}
MAX_NUMBER = 2**53 - 1


def _check(ok):
    if not ok:
        raise ValueError("Dữ liệu báo cáo kinh doanh không đúng mẫu hoặc không cân đối.")


def _object(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs))
    return obj


def _fields(obj, keys, optional=""):
    required = set(keys.split())
    _check(isinstance(obj, dict) and required <= obj.keys() <= required.union(optional.split()))


def _integer(x, minimum=-MAX_NUMBER):
    _check(type(x) is int and minimum <= x <= MAX_NUMBER)


def _quantity(value):
    if value is not None:
        _check(type(value) in (float, int) and math.isfinite(value) and abs(value) <= MAX_NUMBER)


def _text(x, size=256, empty=False):
    _check(isinstance(x, str) and (empty or x.strip()) and len(x) <= size
           and x.isprintable() and not any(c in x for c in "<>"))


def _reference(ref, codes, year, month):
    _fields(ref, "net vat gross throughput handling sheet items units matrix")
    for k in ("net", "vat", "gross", "throughput", "handling"):
        _integer(ref[k])
    _check(re.fullmatch(rf"T0?{month}\.{year}", ref["sheet"], re.I))
    _check(ref["net"] + ref["vat"] == ref["gross"])
    _check(ref["matrix"].keys() == ref["items"].keys() == codes and ref["units"].keys() == UNITS)
    totals = dict.fromkeys(UNITS, 0)
    for code, cells in ref["matrix"].items():
        _check(cells.keys() == UNITS)
        for unit, amount in cells.items():
            if amount is not None:
                _integer(amount)
                totals[unit] += amount
        _integer(ref["items"][code])
        _check(sum(v for v in cells.values() if v is not None) == ref["items"][code])
    for amount in ref["units"].values():
        _integer(amount)
    _check(totals == ref["units"] and sum(totals.values()) == ref["net"])


def _audit(stats, codes):
    audit = stats["audit"]
    counts = "matched c5 weights weightCompared weightEqual vatOnlyCount"
    amounts = "matchedNet matchedGross rentNet rentVat vatOnly"
    _fields(audit, f"{counts} {amounts} weight goods shifts", "evidence")
    for key in counts.split():
        _integer(audit[key], 0)
        _check(audit[key] <= stats["docs"])
    for key in amounts.split():
        _integer(audit[key])
    _quantity(audit["weight"])
    _check(audit["weightEqual"] <= audit["weightCompared"] <= audit["weights"])
    _check(audit["c5"] <= audit["matched"])
    _goods(stats)
    _check(isinstance(audit["shifts"], list) and isinstance(audit.get("evidence", []), list))
    for shift in audit["shifts"]:
        _fields(shift, "unit source target net lines sheet row")
        _check(shift["unit"] in UNITS and shift["source"] in codes and shift["target"] in codes)
        _text(shift["sheet"], 31)
        _integer(shift["row"], 1)
        _integer(shift["lines"], 1)
        _integer(shift["net"])
    for item in audit.get("evidence", []):
        _fields(item, "metric label amount")
        _check(item["metric"] in {"net", "vat"})
        _integer(item["amount"])
        _text(item["label"], 512)


def _goods(stats):
    audit = stats["audit"]
    classified = set()
    for name, item in audit["goods"].items():
        _text(name, empty=True)  # An empty commodity is a valid, unclassified group.
        _check(name not in {"__proto__", "prototype", "constructor"})
        _fields(item, "net vat lines tonQty", "tonBreakdown tonByUnit")
        _integer(item["lines"], 1)
        _integer(item["net"])
        _integer(item["vat"])
        _quantity(item["tonQty"])
        if "tonByUnit" in item:
            units = item["tonByUnit"]
            _check(units.keys() <= {"cl", "bt", "vp", "other"})
            _check(bool(units) == (item["tonQty"] is not None))
            for qty in units.values():
                _check(qty is not None)
                _quantity(qty)
            _check(math.isclose(math.fsum(units.values()), item["tonQty"] or 0,
                                abs_tol=1e-7, rel_tol=1e-14))
        classified.add("tonBreakdown" in item)
        if "tonBreakdown" in item:
            parts = item["tonBreakdown"]
            amounts = "quay ambiguous missing other adjustment"
            _fields(parts, amounts + " unknownQty")
            _integer(parts["unknownQty"], 0)
            _check(parts["unknownQty"] + int(item["tonQty"] is not None) <= item["lines"])
            for key in amounts.split():
                _check(parts[key] is not None)
                _quantity(parts[key])
                if key != "adjustment":
                    _check(parts[key] >= 0)
                if item["tonQty"] is None:
                    _check(parts[key] == 0)
            _check(parts["missing"] == 0 if name else
                   parts["quay"] == parts["ambiguous"] == parts["other"] == 0)
            _check(math.isclose(math.fsum(parts[key] for key in amounts.split()), item["tonQty"] or 0,
                                abs_tol=1e-7, rel_tol=1e-14))
    _check(len(classified) <= 1)
    _check(math.isclose(math.fsum(g["tonQty"] or 0 for g in audit["goods"].values()),
                        stats["tonQty"], abs_tol=1e-7, rel_tol=1e-14))
    for key in ("net", "vat", "lines"):
        _check(stats[key] == sum(g[key] for g in audit["goods"].values()))


def _invoice_diagnostics(stats, native):
    _integer(stats["vatDelta"])
    _check(stats["taxMismatch"] or not stats["vatDelta"])
    if native:
        _integer(stats["vatOnlyCount"], 0)
        _integer(stats["vatOnly"])
        _check(stats["vatOnlyCount"] <= stats["docs"])
        _check(stats["vatOnlyCount"] or not stats["vatOnly"])
    groups = stats["invoiceStatuses"]
    _check(isinstance(groups, dict))
    for code, group in groups.items():
        _check(re.fullmatch(r"0|[1-9][0-9]{0,3}|\?", code))
        _fields(group, "docs lines net vat missingNumbers matchingReferences")
        _integer(group["docs"], 1)
        _integer(group["lines"], 1)
        _integer(group["net"])
        _integer(group["vat"])
        _integer(group["missingNumbers"], 0)
        _integer(group["matchingReferences"], 0)
        _check(group["matchingReferences"] <= group["missingNumbers"] <= group["docs"] <= group["lines"])
    for key in ("docs", "lines", "net", "vat"):
        _check(sum(group[key] for group in groups.values()) == stats[key])
    _check(sum(groups.get(k, {}).get("docs", 0) for k in ("3", "6")) == stats["adjustments"])


def _cargo_review(stats):
    review = stats["cargoReview"]
    _fields(review, "alias inferred service")
    for part in review.values():
        _fields(part, "lines net vat tonQty")
        _integer(part["lines"], 0)
        _integer(part["net"])
        _integer(part["vat"])
        _quantity(part["tonQty"])
        if not part["lines"]:
            _check(part["net"] == part["vat"] == 0 and part["tonQty"] is None)
    goods = stats["audit"]["goods"]
    service = review["service"]
    _check(service["tonQty"] is None)
    _check(bool(service["lines"]) == (SERVICE_GROUP in goods))
    if service["lines"]:
        _check(all(goods[SERVICE_GROUP][k] == v for k, v in service.items()))
    _check(sum(part["lines"] for part in review.values()) + goods.get("", {}).get("lines", 0)
           <= stats["lines"])
    inferred = review["inferred"]
    if inferred["lines"]:
        _check(inferred["net"] > 0 and (inferred["tonQty"] is None or inferred["tonQty"] > 0))


def _stats(stats, codes, *, native=False):
    counts = "docs lines unknown unmapped adjustments nonzero mapped repeatTons repeatCont taxMismatch"
    if not native:
        counts += " candidates"
    required = f"{counts} net vat tonQty byCode audit" + ("" if native else " candidateNet")
    # Snapshots written before the status breakdown remain readable on refresh failure.
    diagnostics = "invoiceStatuses vatDelta" + (" vatOnly vatOnlyCount" if native else "")
    detailed = isinstance(stats, dict) and not stats.keys().isdisjoint(diagnostics.split())
    _fields(stats, required + (" " + diagnostics if detailed else ""), "cargoReview" if detailed else "")
    for key in counts.split():
        _integer(stats[key], 0)
    for key in (("net", "vat") if native else ("net", "vat", "candidateNet")):
        _integer(stats[key])
    _check(stats["docs"] <= stats["lines"] and stats["mapped"] <= stats["nonzero"] <= stats["lines"])
    _check(stats["unmapped"] <= stats["unknown"] <= stats["lines"])
    _check(max(stats.get(k, 0) for k in ("adjustments", "repeatTons", "repeatCont", "candidates", "taxMismatch"))
           <= stats["docs"])
    _check(stats["tonQty"] is not None)
    _quantity(stats["tonQty"])
    if detailed:
        _invoice_diagnostics(stats, native)
    net = vat = c5 = 0
    for code, units in stats["byCode"].items():
        _check(code in codes or code == "?")
        _check(units and units.keys() <= UNITS | {"other"})
        _check(not native or "c5" not in units)
        for unit, pair in units.items():
            _check(isinstance(pair, list) and len(pair) == 2)
            _integer(pair[0])
            _integer(pair[1])
            net += pair[0]
            vat += pair[1]
            if unit == "c5":
                c5 += pair[0]
    _check((net, vat, c5) == (stats["net"], stats["vat"], stats.get("candidateNet", 0)))
    if native:
        _fields(stats["audit"], "goods")
        _goods(stats)
    else:
        _audit(stats, codes)
    if "cargoReview" in stats:
        _cargo_review(stats)


def _diagnostics(diag, month):
    if diag == {}:
        return
    _fields(diag, "month c5Sheet clTons btTons reportCL reportBT teu cargo warnings")
    _integer(diag["month"])
    _check(diag["month"] == month)
    _text(diag["c5Sheet"], 31)
    for key in ("clTons", "btTons", "reportCL", "reportBT", "teu"):
        _quantity(diag[key])
    _check(isinstance(diag["warnings"], list) and isinstance(diag["cargo"], list))
    for warning in diag["warnings"]:
        _text(warning, 512)
    # Discrepancies between the two Excel sources are valid review evidence.
    for item in diag["cargo"]:
        _fields(item, "flow name cl bt total")
        _text(item["flow"])
        _text(item["name"])
        for key in ("cl", "bt", "total"):
            _quantity(item[key])


def _ledger(ledger):
    _fields(ledger, "count known gross units issues nonzero numbered")
    for key in ("count", "known", "nonzero", "numbered"):
        _integer(ledger[key], 0)
    _check(ledger["numbered"] <= ledger["nonzero"] <= ledger["known"] <= ledger["count"])
    if ledger["gross"] is not None:
        _integer(ledger["gross"])
    _check(ledger["units"].keys() <= UNITS)
    for stats in ledger["units"].values():
        _fields(stats, "lines missing estimated net")
        _integer(stats["lines"], 0)
        _integer(stats["missing"], 0)
        _check(type(stats["estimated"]) is bool and stats["missing"] <= stats["lines"])
        if stats["net"] is not None:
            _integer(stats["net"])
            _check(not stats["missing"])
    _check(sum(s["lines"] for s in ledger["units"].values()) == ledger["count"])
    _check(isinstance(ledger["issues"], list))
    for issue in ledger["issues"]:
        _check(isinstance(issue, list) and len(issue) == 4 and issue[0] in UNITS)
        _text(issue[1], 31)
        _integer(issue[2], 1)
        _text(issue[3], 512)


def _spec_index(index, months):
    # Private membership proofs only. Never accept invoice numbers, notes or extra fields.
    _check(isinstance(index, dict) and index.keys() <= {str(m["month"]) for m in months})
    seen = set()
    for m in months:
        names = index.get(str(m["month"]), {})
        _check(isinstance(names, dict))
        for name, block in names.items():
            _fields(block, "keys tons", "payment_keys")
            keys, counts = block["keys"], block["tons"]
            peers = block.get("payment_keys", [])
            goods = m["posted"]["audit"]["goods"]
            _check(isinstance(name, str) and name in goods and isinstance(keys, list)
                   and len(keys) == goods[name]["lines"])
            _check(isinstance(peers, list) and len(peers) <= m["issued"]["audit"]["goods"].get(name, {}).get("lines", 0))
            _check(isinstance(counts, list) and len(counts) == 2)
            for key in (*keys, *peers):
                _check(isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) and key not in seen)
                seen.add(key)
            for mode, count in zip(("posted", "issued"), counts):
                item = m[mode]["audit"]["goods"].get(name, {})
                _integer(count, 0)
                _check(count <= item.get("lines", 0) and bool(count) == (item.get("tonQty") is not None))
            _check(counts[1] <= counts[0])


def parse_report(payload: bytes) -> dict:
    """Validate before using a private aggregate or replacing a last known good file."""
    _check(0 < len(payload) <= MAX_BYTES)
    try:
        report = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_object)
        native = report.get("source") == "bravo"
        _fields(report, "year asOf labels months", "source spec_index" if native else "provisional provisionalAsOf")
        year, months, codes = report["year"], report["months"], report["labels"].keys()
        _integer(year, 1000)
        _check(year <= 9999 and codes and isinstance(months, list) and 1 <= len(months) <= 12)
        baseline = datetime.strptime(report["asOf"], TIME_FORMAT)
        if "provisionalAsOf" in report:
            _check(datetime.strptime(report["provisionalAsOf"], TIME_FORMAT) >= baseline)
        for code, label in report["labels"].items():
            _check(re.fullmatch("[0-9]{3}", code))
            _text(label)
        provisional = report.get("provisional", [])
        _check(isinstance(provisional, list) and len(months) + len(provisional) <= 12)
        for number, month in enumerate(months + provisional, 1):
            posted = month.get("posted", {}).get("invoiceStatuses")
            issued = month.get("issued", {}).get("invoiceStatuses")
            if posted is not None or issued is not None:
                _check(isinstance(posted, dict) and issued == {
                    str(k): posted[str(k)] for k in PUBLISHED if str(k) in posted
                })
            if "cargoReview" in month.get("posted", {}) or "cargoReview" in month.get("issued", {}):
                for key in ("alias", "inferred", "service"):
                    _check(month["issued"]["cargoReview"][key]["lines"]
                           <= month["posted"]["cargoReview"][key]["lines"])
            if native:
                _fields(month, "month posted issued")
                _integer(month["month"])
                _check(number == month["month"])
                for key in ("posted", "issued"):
                    _stats(month[key], codes, native=True)
                _check(month["posted"]["docs"] > 0)
                for key in ("docs", "lines"):
                    _check(month["issued"][key] <= month["posted"][key])
                continue
            if number <= len(months):
                _fields(month, "month ref posted issued excluded c5Count diag", "ledger")
                _reference(month["ref"], codes, year, number)
            else:
                _fields(month, "month posted issued excluded c5Count diag")
                _check(month["c5Count"] == 0 and month["diag"] == {})
            _integer(month["month"])
            _check(month["month"] == number)
            _integer(month["c5Count"], 0)
            for account, amount in month["excluded"].items():
                _check(re.fullmatch(r"[0-9.]{1,24}|\?", account))
                _integer(amount)
            for key in ("posted", "issued"):
                _stats(month[key], codes)
                if number > len(months):
                    _check(month[key]["audit"]["matched"] == 0 and not month[key]["audit"]["shifts"]
                           and not month[key]["audit"].get("evidence"))
            _check(month["posted"]["docs"] > 0)
            _check(month["posted"]["candidates"] <= month["c5Count"])
            for key in ("docs", "lines", "candidates"):
                _check(month["issued"][key] <= month["posted"][key])
            _diagnostics(month["diag"], number)
            if "ledger" in month:
                _ledger(month["ledger"])
        if "spec_index" in report:
            _spec_index(report["spec_index"], months)
        return report
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError, KeyError):
        raise ValueError("Dữ liệu báo cáo kinh doanh không đúng mẫu hoặc không cân đối.") from None


def report_path():
    path = os.environ.get("DASHBOARD_BUSINESS_FILE")
    if path:
        return Path(path)
    state = os.environ.get("DASHBOARD_STATE_PATH")
    return Path(state).with_name(DEFAULT_PATH.name) if state else DEFAULT_PATH


def report_digest(data):
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_report(path=None) -> dict:
    """Read either private format. The UI only consumes the Bravo projection."""
    if __package__:
        from .control_store import ControlError
    else:
        from control_store import ControlError

    try:
        if path is None:
            path = report_path()
        if not path.is_file():
            raise FileNotFoundError
        with path.open("rb") as handle:
            report = parse_report(handle.read(MAX_BYTES + 1))
        canonical = {k: report[k] for k in ("year", "labels", "months")}
        if "spec_index" in report:
            canonical["spec_index"] = report["spec_index"]
        report["report_id"] = report_digest(canonical)
        return report
    except FileNotFoundError:
        raise ControlError(503, "BUSINESS_REPORT_MISSING",
                           "Chưa có dữ liệu báo cáo kinh doanh. Vui lòng liên hệ quản trị viên.") from None
    except (OSError, ValueError):
        raise ControlError(503, "BUSINESS_REPORT_INVALID",
                           "Không đọc được báo cáo kinh doanh. Vui lòng kiểm tra tệp tổng hợp.") from None
