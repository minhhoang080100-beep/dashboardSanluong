"""Evidence from complete, verified Bravo service combinations at Cửa Lò."""

import re

from .tonnage import normalize_unit as clean


# These keys are checked against the live catalogue, including exact ID and code.
CATALOGUE_KEYS = {
    "đá rời": (2130, "DR"),
    "gas": (2135, "GA"),
}

# Keep the service title, account, billing unit and category together. Reusing
# a service ID under a different title must not silently attach a commodity.
_SERVICES = {
    933: ("tiền công bảo vệ hàng trong bãi", "012", "tháng"),
    935: ("phí thuê đất làm bãi tập kết đá", "003", "m2"),
    1018: ("cước thuê kho cfs", "003", "m2"),
    1248: ("dịch vụ giao nhận ủy thác", "004", "tấn"),
    1912: ("dịch vụ bốc xếp cont 20''-kho", "002", "cont"),
    1838: ("nâng hạ phục vụ đóng rút cont", "001", "cont"),
    4637: ("dịch vụ kiểm đếm hàng tại cảng", "004", "tấn"),
    928: ("hàng thông qua cảng", "012", "tấn"),
    952: ("phí bảo vệ đường ống và đảm bảo antt", "012", "chuyến"),
    14501375: ("phí đảm bảo antt", "012", "tấn"),
}
_RENT = re.compile(r"(?:cước )?thuê bãi(?: đất)? tháng (0?[1-9]|1[0-2])[./](?:20)?([0-9]{2})")
_PORT = re.compile(r"hàng thông qua cảng tàu (\w[\w .-]*)")
_PORT_LINE = re.compile(r"hàng thông qua cảng \( *tàu (\w[\w .-]*) *\)")
_WAREHOUSE = re.compile(r"dịch vụ bốc xếp cont 20'{1,2} *(?:-|<=>) *kho \w+(?: *\( *\w+ \w+ *\))?")
_STUFFING = re.compile(
    r"đóng hàng xe [–-] container 20 feet; nâng hạ "
    r"(?:(\w+) bãi|container bãi cảng ↔ xe; vận chuyển bãi cảng ↔ kho)"
    r" tại cảng [\w .-]+ theo số [\w ./-]+"
)


def _eligible(r):
    return (r.account == "51131" and r.copies == 1 and type(r.invoice_status) is int
            and r.invoice_status == 1 and r.service in _SERVICES
            and _SERVICES[r.service] == (clean(r.service_name), (r.category or "").strip(), clean(r.uom)))


def _direct(r, target):
    return (r.group_id == r.commodity == target[0] and r.group_code == target[1]
            and clean(r.cargo_name) == target[2])


def _consistent(group, target):
    return all((r.group_id is None and r.commodity is None) or _direct(r, target) for r in group)


def _rental_period(header, booked):
    # This template occurs around month boundaries. This is only a guard,
    # never a reason to change the accounting date.
    period = _RENT.fullmatch(header)
    if not period or not booked:
        return False
    offset = (2000 + int(period[2]) - booked.year) * 12 + int(period[1]) - booked.month
    return abs(offset) <= 1


def invoice_label(group, header, details):
    """Return the sole candidate for blank lines, subject to cargo.py conflict checks."""
    if len(group) < 2 or not all(_eligible(row) for row in group):
        return None
    services = {row.service for row in group}
    if not all(r.qty and r.qty > 0 and r.amount and r.amount > 0 for r in group):
        return None
    if services == {933, 935, 1018} and len(group) == 3 and not any(details):
        if _rental_period(header, group[0].booked) and _consistent(group, (2130, "DR", "đá rời")):
            return "đá rời"
    cont = (2117, "CO", "cont")
    if services == {1248, 1912} and len(group) == 2 and _consistent(group, cont):
        if header == "cước bốc xếp cont - kho" and not any(details):
            return "cont"
        if header == "đóng rút cont - kho" and all(
                (_WAREHOUSE.fullmatch(d) and "dây sling" not in d) if r.service == 1912 else not d
                for r, d in zip(group, details)):
            return "cont"
    if len(group) == 2 and services in ({928, 952}, {928, 14501375}):
        main, fee = sorted(group, key=lambda r: r.service)
        if not _direct(main, (2135, "GA", "gas")) or fee.group_id is not None or fee.commodity is not None:
            return None
        if fee.service == 14501375 and fee.qty != main.qty:
            return None
        if fee.service == 952 and fee.qty != 1:
            return None
        by_service = {r.service: d for r, d in zip(group, details)}
        title = _PORT.fullmatch(header)
        detail = _PORT_LINE.fullmatch(by_service[928])
        if title and detail and title[1].strip() == detail[1].strip() and not by_service[fee.service]:
            return "gas"
    if services in ({1838}, {4637}):
        if not _consistent(group, cont) or not any(_direct(r, cont) for r in group):
            return None
        if services == {1838} and header == "cước đóng hàng xe - cont":
            # A short form of the handling operation must also appear on
            # a line already coded by Bravo, before treating ';' as steps.
            steps = [_STUFFING.fullmatch(d) for d in details]
            if all(steps):
                known = {step[1] for r, step in zip(group, steps) if r.commodity and step[1]}
                if known and all(step[1] is None or step[1] in known for step in steps):
                    return "cont"
        if services == {4637} and not re.search(r"\b(?:ngoài|trừ|miễn|khác)\b", header):
            if re.fullmatch(r"[\w .-]*\bkiểm đếm\b[\w .-]* \( *[1-9]\d* cont *\)", header) and all(
                    re.fullmatch(r"dịch vụ kiểm đếm hàng tại cảng [\w .-]+ theo số [\w ./-]+", d) for d in details):
                return "cont"
    return None
