"""Classify service quantities for review. No physical throughput is inferred."""
from collections import Counter
from decimal import Decimal
from unicodedata import normalize

# Pairs observed in the authorized sales catalogue. A renamed or repurposed
# item must not silently become a loading line. Deliberately exclude internal
# storage moves, bagging, stripping, tally, weighing and generic package fees.
QUAY_SERVICES = {
    679: "Bốc xếp bãi - tàu",
    878: "Bốc xếp tàu - xe",
    887: "Bốc xếp tàu - xe",
    893: "Bốc xếp tàu - bãi",
    897: "Bốc xếp kho - tàu",
    900: "Bốc xếp xe - tàu",
    906: "Bốc xếp bãi - tàu",
    909: "Bốc xếp tàu - kho",
    960: "Cước Bốc xếp tàu - xe đổ bãi",
    1246: "Dịch vụ Bốc xếp tàu - kho",
    1247: "Dịch vụ Bốc xếp tàu - xe",
    1676: "Cước bốc xếp cầu - tàu",
    1772: "Bốc xếp Bãi tàu",
    1774: "Bốc xếp tàu - Xe",
    1794: "Bốc xếp tàu xe",
    14500735: "Bốc xếp tàu -xe ( bằng cẩu bờ )",
    14501655: "Bốc xếp bãi tàu ( Bằng cẩu bờ )",
    14501695: "Bốc xếp xe - tàu ( bằng cẩu bờ )",
    14553215: "Cước bốc xếp tàu - xe đi thẳng",
}
BUCKETS = ("quay", "ambiguous", "missing", "other", "adjustment")


def _name(value):
    return " ".join(normalize("NFC", value or "").casefold().split())


def normalize_unit(value):
    """Match canonical Unicode and spacing without converting sizes or guessing units."""
    return _name(value)


def _is_quay(row):
    expected = QUAY_SERVICES.get(row.service)
    return bool(expected and (row.category or "").strip() == "002"
                and _name(getattr(row, "service_name", None)) == _name(expected))


def empty_breakdown():
    return dict.fromkeys(BUCKETS, Decimal(0)) | {"unknownQty": 0}


def allocate(bill, goods):
    """Every tonne row enters one bucket. Never deduplicate by equal quantity."""
    rows = [r for r in bill["lines"] if normalize_unit(r.uom) == "tấn"]
    # Include incomplete and reversed movement lines in this count too.
    movements = Counter(r.commodity for r in rows if _is_quay(r))
    for row in rows:
        name = (getattr(row, "cargo_name", None) or "").strip() if row.commodity is not None else ""
        values = goods[name]["tonBreakdown"]
        if row.qty is None:
            values["unknownQty"] += 1
            continue
        if row.invoice_status in (3, 6) or row.qty <= 0 or row.amount <= 0:
            key = "adjustment"
        elif not name:
            key = "missing"
        elif not _is_quay(row):
            key = "other"
        elif movements[row.commodity] != 1 or bill["unit"] not in ("cl", "bt"):
            key = "ambiguous"
        else:
            key = "quay"
        values[key] += Decimal(str(row.qty))


def finish(goods):
    for item in goods.values():
        breakdown = item["tonBreakdown"]
        if sum(breakdown[k] for k in BUCKETS) != (item["tonQty"] or 0):
            raise ValueError("Phân loại tấn dịch vụ không khớp dòng hóa đơn.")
        for k in BUCKETS:
            breakdown[k] = float(breakdown[k])
