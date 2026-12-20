"""Evidence from complete, verified Bravo service combinations at Cửa Lò."""

import re

from .tonnage import normalize_unit as clean


# These keys are checked against the live catalogue, including exact ID and code.
CATALOGUE_KEYS = {
    "đá rời": (2130, "DR"),
    "gas": (2135, "GA"),
    "kaly": (2125, "KALY"),
    "tôn cuộn": (3492, "TCUON"),
}

# Keep the service title, account, billing unit and category together. Reusing
# a service ID under a different title must not silently attach a commodity.
_SERVICES = {
    878: ("bốc xếp tàu - xe", "002", "tấn"),
    885: ("phí cân hàng", "004", "tấn"),
    897: ("bốc xếp kho - tàu", "002", "tấn"),
    900: ("bốc xếp xe - tàu", "002", "tấn"),
    1031: ("phí giao nhận ủy thác", "004", "tấn"),
    1059: ("bốc xếp xe - kho", "003", "tấn"),
    4596: ("nâng xếp hóng", "007", "ka"),
    933: ("tiền công bảo vệ hàng trong bãi", "012", "tháng"),
    935: ("phí thuê đất làm bãi tập kết đá", "003", "m2"),
    1018: ("cước thuê kho cfs", "003", "m2"),
    1248: ("dịch vụ giao nhận ủy thác", "004", "tấn"),
    1284: ('rút cont 20" - bãi', "001", 'cont 20"'),
    3481: ("nâng hạ bãi - ô tô", "001", "cont"),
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
    if r.account != "51131" or r.copies != 1 or r.service not in _SERVICES:
        return False
    name, code, unit = _SERVICES[r.service]
    category = (r.category or "").strip()
    return (name == clean(r.service_name) and unit == clean(r.uom)
            and (category == code or (r.service == 1059 and category == "002")))


def _direct(r, target):
    return (r.group_id == r.commodity == target[0] and r.group_code == target[1]
            and clean(r.cargo_name) == target[2])


def _consistent(group, target):
    return all((r.group_id is None and r.commodity is None) or _direct(r, target) for r in group)


def _yard_pair(group, header, details, cont):
    # Both forms describe two legs of a lift. Neither the service name nor
    # the unit alone establishes what is billed on a mixed freight invoice.
    if len(group) != 2 or group[0].line == group[1].line or not _consistent(group, cont):
        return None
    if any(r.line is None or r.qty != group[0].qty or r.qty % 1 or clean(r.header_description) != header
           or (r.group_id is None and (r.group_code or r.cargo_name)) for r in group):
        return None
    if group[0].service == 3481:
        if header == "cước nâng/hạ cont" and not any(details):
            return "cont"
    elif group[0].service == 1284 and header == "cước nâng hạ cont":
        lift = "nâng bãi cảng - ô tô ( cont rỗng )"
        lower = "hạ ô tô - bãi cảng ( cont hàng )"
        if set(details) == {lift, lower} and _direct(group[details.index(lift)], cont):
            return "cont"
    return None


def _rental_period(header, booked):
    # This template occurs around month boundaries. This is only a guard,
    # never a reason to change the accounting date.
    period = _RENT.fullmatch(header)
    if not period or not booked:
        return False
    offset = (2000 + int(period[2]) - booked.year) * 12 + int(period[1]) - booked.month
    return abs(offset) <= 1


def _quay_label(group, services, header, details):
    # Match complete invoices, never infer from a single generic handling fee.
    # Quantities constrain the pattern and are not a calculation of throughput.
    if len(services) != len(group):
        return None
    line = {r.service: r for r in group}
    text = {r.service: d for r, d in zip(group, details)}
    if services == {878, 4596}:
        if not re.fullmatch(r"cước (?:bx|bốc xếp) tàu \w[\w .-]*", header):
            return None
        if text[878] not in ("", "bốc xếp tàu - xe ( cẩu bờ )"):
            return None
        if text[4596] not in ("", "thuê máy nâng xếp hóng", "thuê máy nâng rút hóng"):
            return None
        if line[4596].qty % 1 == 0 and _consistent(group, (*CATALOGUE_KEYS["tôn cuộn"], "tôn cuộn")):
            return "tôn cuộn"
    if services in ({897, 900, 1031, 1059}, {885, 897, 900, 1031, 1059}):
        if not re.fullmatch(r"cước bốc xếp tàu \w[\w .-]*", header):
            return None
        if any(d for key, d in text.items() if key != 1059) or text[1059] not in ("", "bốc xếp xe hạ kho"):
            return None
        if line[897].qty != line[1059].qty or line[1031].qty != 2 * line[897].qty:
            return None
        if _consistent(group, (*CATALOGUE_KEYS["kaly"], "kaly")):
            return "kaly"
    return None


_TRUCK_NOTES = {
    1232: ("bốc xếp,gạt hàng,hàng qua cân,sử dụng cẩu cảng", "tấn"),
    1235: ("gạt hàng,thuê máy", ""),
}
_ROUTE = re.compile(
    r"cước vận chuyển từ kho [\w .-]+ cảng [\w .-]+ sang [\w .-]+ cảng [\w .-]+"
    r" \( *tàu (\w[\w .-]*)\) bao \w+ \w+ xe \w+:"
)


def _truck_label(group, header, details):
    # The cargo is explicit in the header. Confirm that the single zero-value
    # note describes the same vessel and that the paid lines only list trucks.
    title = re.fullmatch(r"vận chuyển kaly tàu (\w[\w .-]*)", header)
    if not title or not _consistent(group, (*CATALOGUE_KEYS["kaly"], "kaly")):
        return None
    notes = 0
    for r, text in zip(group, details):
        if r.account != "51181" or r.copies != 1 or (r.category or "").strip() != "009":
            return None
        if r.service == 2343:
            if (clean(r.service_name) != "cước vận chuyển" or clean(r.uom) != "tấn"
                    or not r.qty or r.qty <= 0 or not r.amount or r.amount <= 0
                    or not re.fullmatch(r"[0-9]{2}[a-z] [0-9]{5}", text)):
                return None
        elif r.service in _TRUCK_NOTES:
            route = _ROUTE.fullmatch(text)
            if (not route or route[1].strip() != title[1].strip()
                    or (clean(r.service_name), clean(r.uom)) != _TRUCK_NOTES[r.service]
                    or r.qty != 0 or r.amount != 0 or r.tax != 0):
                return None
            notes += 1
        else:
            return None
    return "kaly" if notes == 1 else None


def invoice_label(group, header, details):
    """Return the sole candidate for blank lines, subject to cargo.py conflict checks."""
    if len(group) < 2:
        return None
    services = {row.service for row in group}
    # The posted steel pair also occurs before issue. Classification does
    # not change the independent issued/posted filters in the report.
    status = group[0].invoice_status
    if any(type(r.invoice_status) is not int or r.invoice_status != status for r in group):
        return None
    if 2343 in services and status in (0, 1, 2):
        return _truck_label(group, header, details)
    if not all(_eligible(row) for row in group):
        return None
    # Payment does not change eligibility for the verified KALY and stone
    # combinations used in the specification editor. Keep other gates intact.
    paid_review = status == 2 and (1031 in services or services == {933, 935, 1018})
    if status != 1 and not paid_review and not (status == 0 and services == {878, 4596}):
        return None
    if not all(r.qty and r.qty > 0 and r.amount and r.amount > 0 for r in group):
        return None
    if services & {1031, 4596}:
        return _quay_label(group, services, header, details)
    if services == {933, 935, 1018} and len(group) == 3 and not any(details):
        if _rental_period(header, group[0].booked) and _consistent(group, (2130, "DR", "đá rời")):
            return "đá rời"
    cont = (2117, "CO", "cont")
    if services in ({1284}, {3481}):
        return _yard_pair(group, header, details, cont)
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
