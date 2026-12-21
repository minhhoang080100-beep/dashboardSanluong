"""Advisory evidence for missing items. Never feed suggestions into Bravo totals."""
from collections import defaultdict
from itertools import groupby

from .invoices import line_key
from .tonnage import normalize_unit


# Only reviewed service combinations. A standalone fee, however frequent, is
# not evidence of cargo. Validate the labels and units as well as the IDs.
_SERVICES = {
    1619: ("51181", {"009"}, "", ""),
    2343: ("51181", {"009"}, "tấn", "Cước vận chuyển"),
    928: ("51131", {"012"}, "tấn", "Hàng thông qua Cảng"),
    1814: ("51131", {"012"}, "tấn", "Phí vệ sinh môi trường"),
    1806: ("51131", {"012"}, "tấn", "Phí đảm bảo ANTT"),
    952: ("51131", {"012"}, "chuyến", "Phí bảo vệ đường ống và đảm bảo ANTT"),
    960: ("51132", {"002", "012"}, "tấn", "Cước Bốc xếp tàu - xe đổ bãi"),
    666: ("51132", {"002"}, "tấn", "Xe cảng chuyển tải từ cầu cảng - bãi"),
    894: ("51132", {"004"}, "tấn", "Phí cân hàng"),
    1801: ("51132", {"012"}, "máy", "Máy CH vào cảng phục vụ chế biến"),
}
_PATTERNS = {
    (1619, 2343): ("Tôn cuộn", "coil"),
    (928, 1814): ("Nhựa Lỏng", "liquid"),
    (928, 1806): ("GAS", "liquid"),
    (928, 952): ("GAS", "liquid"),
    (666, 960): ("Than", "coal"),
    (894, 960): ("Than", "coal"),
    (666, 894, 960): ("Than", "coal"),
    (894, 960, 1801): ("Than", "coal"),
}


def _profile(lines):
    if any(r.service not in _SERVICES or r.copies != 1 or r.invoice_status not in (1, 2) for r in lines):
        return None
    services = tuple(sorted({r.service for r in lines}))
    if services not in _PATTERNS:
        return None
    codes, tonnes = set(), set()
    for r in lines:
        account, categories, unit, name = _SERVICES[r.service]
        category = (r.category or "").strip()
        if ((r.account or "").strip() != account or category not in categories
                or normalize_unit(r.uom) != unit or (r.service_name or "").strip() != name):
            return None
        codes.add((r.service, category))
        if r.service == 1619:
            if r.qty != 0 or r.amount != 0 or r.tax != 0 or r.cargo_issue not in (None, "values"):
                return None
        elif not r.qty or r.qty < 0 or not r.amount or r.amount < 0 or (r.tax or 0) < 0:
            return None
        if unit == "tấn":
            tonnes.add(r.qty)
    if 928 in services and (len(lines) != 2 or len(tonnes) != 1
                            or any(r.qty != 1 for r in lines if r.service == 952)):
        return None
    return services, frozenset(codes), len(tonnes) == 1


def suggestions(rows):
    """Compare whole, ordered documents within this read. Count documents, never rows."""
    controls, candidates = defaultdict(set), defaultdict(list)
    blocked = set()
    for doc, group in groupby(rows, key=lambda r: r.doc):
        lines = list(group)
        profile = _profile(lines)
        if not profile:
            continue
        label, _ = _PATTERNS[profile[0]]
        # A contradictory cargo anywhere on a matching bill vetoes this pattern.
        if any(r.cargo_name and normalize_unit(r.cargo_name) != normalize_unit(label) for r in lines):
            blocked.add(profile)
            continue
        paid = [r for r in lines if r.service != 1619]
        if all(r.commodity is not None and r.cargo_name and not r.cargo_source for r in paid):
            controls[profile].add(doc)
        elif all(r.commodity is None and not r.cargo_source and r.cargo_issue == "unmatched" for r in paid):
            candidates[profile].extend(paid)
    result = {}
    for profile, lines in candidates.items():
        count = len(controls[profile])
        if profile in blocked or count < 3:
            continue
        services = profile[0]
        label, code = _PATTERNS[services]
        fees = " + ".join(map(str, services))
        reason = (f"Trong kỳ tra cứu, {count} chứng từ có cùng tổ hợp dịch vụ {fees} "
                  f"và mã hàng trực tiếp đều ghi {label}. Cần đối chiếu chứng từ gốc.")
        for r in lines:
            result[line_key(r)] = dict(code=code, label=label, reason=reason)
    return result
