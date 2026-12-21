"""Conservative matching for Bravo sales. Never use amounts or free text as labels."""
from collections import Counter, namedtuple
from itertools import groupby
import hashlib
import json
import re

from .invoice_rules import CATALOGUE_KEYS, invoice_label
from .tonnage import normalize_unit as clean


SERVICE_GROUP = "Dịch vụ không gắn mặt hàng"
# Only these fields leave the source reader. In particular, discard descriptions.
_FIELDS = ("doc copies booked invoice_status gross_weight invoice_number matching_reference "
           "gross subtotal vat line account category amount tax service service_name canteen uom qty").split()
SalesLine = namedtuple("SalesLine", _FIELDS + ["commodity", "cargo_name", "cargo_source", "cargo_issue",
                                               "document_match", "spec_document", "review_evidence"],
                       defaults=(None, False, None, None))

# Require the current target ID, code and name to agree before using an alternative source.
TARGETS = {
    **CATALOGUE_KEYS,
    "gỗ viên nén": (14558655, "GVNEN"),
    "cont": (2117, "CO"),
    "urea": (2126, "U"),
    "npk": (2129, "NPK"),
    "quặng": (2118, "Q"),
    "than": (2116, "T"),
}

# Service identifiers are scoped to the Bravo catalogue. An ID alone, a revenue
# category alone or a missing commodity alone does not identify a non-cargo service.
SERVICES = (
    ({"005", "012", "010"}, {"grt*h"}, {
        1129: "Phí cầu bến", 1571: "Tiền tàu cập cầu và dịch vụ hỗ trợ",
        1816: "Tiền tàu cập mạn và dịch vụ hỗ trợ", 467: "Phí cầu bến và dịch vụ hổ trợ",
        14526895: "Phí cập cầu", 14527015: "Phí cập mạn", 3572: "Tiện ích cập cầu",
        3571: "Phí dịch vụ tiện ích", 3573: "Tiện ích cập mạn",
        14526935: "Phí dịch vụ tiện ích cập cầu", 14527055: "Phí dịch vụ tiện ích cập mạn",
    }),
    ({"010", "012"}, {"lần", "lan"}, {
        466: "Phí đổ rác SH", 1555: "Phí buộc/cởi dây", 1549: "Tiền buộc dây",
        1550: "Cởi dây", 464: "Buộc cởi dây", 892: "Phí buộc cởi dây",
        1208: "Phí buộc dây", 1670: "Tiền mở dây",
    }),
    ({"005", "010"}, {"m3"}, {
        465: "Phí cấp nước ngọt SH", 1101: "Tiền nước SH", 1127: "Nước sinh hoạt",
        899: "Cấp nước", 1667: "Cấp nước",
    }),
    ({"008"}, {"tháng"}, {968: "Thuê nhà", 1061: "Thuê phòng làm việc"}),
    ({"010", "012"}, {"kw", "kwh"}, {977: "Điện năng tiêu thụ", 872: "Tiền điện"}),
    ({"005"}, {"tháng"}, {1862: "Phí neo đậu 4 tàu lai tại cầu cảng"}),
    ({"012"}, {"giờ"}, {1544: "Tiền tàu cập cầu"}),
)

# Container moves with an explicit container service and unit. Exclude generic
# lifting, vessel hatch work, stuffing and mixed services seen with other cargo.
CONTAINER_MOVES = {
    1154: 'Bốc xếp tàu <=> xe (20"F)', 1163: 'Bốc xếp tàu <=> xe (40"F)',
    1195: 'Bốc xếp tàu <=> xe (40"E)', 1161: 'Bốc xếp tàu <=> xe (20"E)',
    1150: 'Bốc xếp tàu <=> bãi (20"F)', 1151: 'Bốc xếp tàu <=> bãi (40"F)',
    1153: 'Bốc xếp tàu <=> bãi (40"E)', 1152: 'Bốc xếp tàu <=> bãi (20"E)',
    1149: 'Bốc xếp bãi <=> bãi (40"F)', 1159: 'Bốc xếp bãi <=> bãi (20"E)',
    4634: 'Bốc xếp xe/bãi <=> bãi/xe (20"F)', 4631: 'Bốc xếp xe/bãi <=> bãi/xe (20"E)',
    4632: 'Bốc xếp xe/bãi <=> bãi/xe (40"F)', 4633: 'Bốc xếp xe/bãi <=> bãi/xe (40"E)',
    1176: 'Chuyển cont tàu - cầu - tàu (40"F)', 1162: 'Chuyển cont tàu - cầu - tàu (20"F)',
    1166: 'Chuyển cont tàu - cầu - tàu (40"E)', 1147: 'Chuyển cont tàu - cầu - tàu (20"E)',
    1324: "Bốc xếp Con't - xe", 951: "Nâng hạ cont",
    1659: 'Bốc xếp tàu <=> bãi (45"F)', 1660: 'Bốc xếp tàu <=> bãi (45"E)',
    1758: "Bốc xếp bãi <=> tàu (20''E)", 1759: "Bốc xếp bãi <=> tàu (40''E)",
}
# The same service may also be used for stuffing goods. Require a lift/yard
# heading, the exact size and an empty or purely operational line description.
_YARD_NAMES = {1325: "Bốc xếp Con't - con't", 4692: "Cont 45"}
_YARD_UNITS = {1325: "cont 40", 4692: "cont 45"}
_YARD_HEADER = re.compile(r"(?:cước )?nâng(?: hạ|/hạ| bãi) cont")
_YARD_DETAIL = re.compile(
    r"(?:nâng bãi(?: cảng)? *- *ô ?tô|hạ ô ?tô *- *bãi|đảo chuyển cont)"
    r"(?: *\( *cont (?:hàng|rỗng) *\))?"
)
HANDLING = {
    1246: "Dịch vụ Bốc xếp tàu - kho", 1247: "Dịch vụ Bốc xếp tàu - xe",
    1248: "Dịch vụ giao nhận ủy thác", 1272: "Dịch vụ Bốc xếp kho <=> xe",
    1682: "Dịch vụ đóng dấu bao",
}
TRANSPORT = {2343: "Cước vận chuyển"}
PACKAGE = {1938: "Cước dịch vụ bốc xếp trọn gói"}
_ACTION = re.compile(
    r"(?:cước )?(bốc xếp|vận chuyển) (urea|kaly|npk|quặng)"
    r"(?: sắt|(?: \w+)? bao(?: \w+)?| \w+(?= \())?(?: \( *\w+ *\))?(?: tàu [\w .-]+)?"
)
_ORE_ROUTE = re.compile(
    r"cước tàu .{1,100} vận chuyển quặng sắt từ cảng .{1,100} (?:đi|đến) cảng .{1,100} theo hợp đồng\b"
)
_EXCEPTION = re.compile(
    r"\b(không|chưa|giảm|hoàn|hủy|huỷ|hủy bỏ|thay thế|điều chỉnh|hỗn hợp|nhiều loại|kaly rời|ngoại trừ)\b"
)
_MIXED = re.compile(r"\b(và|hoặc|kèm theo hàng)\b|[+&;]")
_SLING_METHOD = re.compile(r"(dịch vụ bốc xếp tàu - (?:kho|xe)) \( *bằng dây sling *\)")
_URE_HEADER = re.compile(r"cước bốc xếp ure \( *\w+ *\) tàu [\w .-]+")
_WEIGH_PAIR = {1038: "Phí cân hàng (xuất thẳng tàu)", 1053: "Phí cân hàng (nhập chờ xuất)"}
_HATCH = {864: "Đóng/mở hầm tàu"}
_YARD_TRANSFER = {1833: "Nâng đảo chuyển P.vụ BX tàu (20F)", 1834: "Nâng đảo chuyển P.vụ BX tàu (40F)"}
_SHIP_SUFFIX = r"[\w .-]+(?: *\([\w ./-]+\))?"
_HATCH_LIFT = re.compile(r"phí cẩu bờ đóng/mở nắp hầm tàu (" + _SHIP_SUFFIX + r")")
_HATCH_DETAIL = re.compile(r"(?:phí cẩu bờ )?đóng/mở hầm tàu(?: *\([\w ./-]+\))?")
_QUAY_HEADER = re.compile(r"cước bốc xếp tàu " + _SHIP_SUFFIX + r"(?: *- *\w+ cầu)?")
_SCALE_HEADER = re.compile(r"phí cân hàng tàu " + _SHIP_SUFFIX)
_QUAY_MOVES = {1150, 1151, 1152, 1153, 1154, 1161, 1163, 1195, 1659, 1660, 1758, 1759}


def _matches(row, allowed):
    return row.service in allowed and clean(row.service_name) == clean(allowed[row.service])


def _operation(row, category, unit, services):
    return ((row.category or "").strip() == category and clean(row.uom) == unit
            and _matches(row, services))


def _explicit(row):
    if row.commodity is not None:
        return row.commodity, (row.cargo_name or "").strip(), None
    if row.group_id is not None:
        if (row.group_id == 2235 and row.group_code == "GVN" and row.group_parent == 2008
                and clean(row.group_parent_name) == "tien luong" and clean(row.group_name) == "gỗ viên nén"):
            return "gỗ viên nén"
        return None
    unit, code = clean(row.uom), (row.category or "").strip()
    if any(code in codes and unit in units and _matches(row, services)
           for codes, units, services in SERVICES):
        return None, SERVICE_GROUP, "service"
    return None


def _cargo_detail(row, detail, companions):
    # "Nắp hầm" is also a catalogue item. On the exact hatch-opening fee
    # template it is equipment. Keep the trailing text for conflict checks.
    if row.service == 864 and 864 in companions:
        lift = _HATCH_LIFT.fullmatch(detail)
        if lift:
            return lift[1]
    # Dây Sling also exists as a commodity. Ignore only the exact equipment
    # clause on a matching handling line. Never discard another cargo label.
    if (row.group_id is None and row.service in (1246, 1247)
            and (row.category or "").strip() == "002" and clean(row.uom) == "tấn"
            and _matches(row, HANDLING)):
        method = _SLING_METHOD.fullmatch(detail)
        if method and method[1] == clean(row.service_name):
            return ""
    return detail


def _positive(row):
    return (type(row.invoice_status) is int and row.invoice_status in (0, 1, 2)
            and row.amount is not None and row.amount > 0 and row.qty is not None and row.qty > 0)


def _container_services(group, header, details, choices):
    """Recognise complete service combinations, never propagate a neighbouring cargo ID."""
    services = {r.service for r in group}
    if not services.intersection({864, 1038, 1053, 1833, 1834, 3489}):
        return set()
    if any(not _positive(r) or r.copies != 1 or r.account != group[0].account for r in group):
        return set()
    if services == _WEIGH_PAIR.keys() and len(group) == 2 and _SCALE_HEADER.fullmatch(header):
        if not any(details) and all(_operation(r, "004", "cont", _WEIGH_PAIR) for r in group):
            return services
    if services == {3489} and header == "cước đóng hàng xe - cont":
        if not any(details) and all(_operation(r, "002", "cont", {3489: "Cước vận chuyển"}) for r in group):
            return services
    if 864 in services and _QUAY_HEADER.fullmatch(header) and services & _QUAY_MOVES:
        for row, text, choice in zip(group, details, choices):
            if _operation(row, "001", "nắp", _HATCH):
                if text and not (_HATCH_LIFT.fullmatch(text) or _HATCH_DETAIL.fullmatch(text)):
                    return set()
            elif not _operation(row, "001", "cont", CONTAINER_MOVES) and not (choice and choice[2] == "service"):
                return set()
        return {864}
    if header == "cước bốc xếp" and services.intersection(_YARD_TRANSFER):
        sizes = {1833: ("20f", {4631, 4634}), 1834: ("40f", {4632, 4633})}
        matched = set()
        for row, text in zip(group, details):
            if _operation(row, "001", "cont", _YARD_TRANSFER):
                size, moves = sizes[row.service]
                if not moves.intersection(services):
                    return set()
                if text and not re.fullmatch(r"nâng đảo chuyển \w+/vụ xuất nhập bãi \(" + size + r"\)", text):
                    return set()
                matched.add(row.service)
            elif row.service not in {4631, 4632, 4633, 4634} or not _operation(row, "001", "cont", CONTAINER_MOVES):
                return set()
        return matched
    return set()


def _infer(row, header, detail):
    if row.group_id is not None or not _positive(row):
        return None
    unit, code = clean(row.uom), (row.category or "").strip()
    if (code == "001" and _matches(row, CONTAINER_MOVES)
            and (unit == "cont" or (unit == "cont 20" and row.service == 1324))):
        return "cont"
    if (code == "001" and _matches(row, _YARD_NAMES) and unit == _YARD_UNITS[row.service]
            and _YARD_HEADER.fullmatch(header) and (not detail or _YARD_DETAIL.fullmatch(detail))):
        return "cont"
    if _operation(row, "009", "cont", {14388975: "Phí dịch vụ hun trùng cont"}) and not detail:
        return "cont"
    if _operation(row, "002", "tấn", {915: "Máy xúc Cảng vun than khi làm tàu"}) and not detail:
        return "than"
    if unit != "tấn":
        return None
    # Only a direct action + cargo phrase is usable. A word in a vessel name is insufficient.
    if code == "009" and _matches(row, PACKAGE) and _ORE_ROUTE.match(detail):
        return "quặng"
    if code in ("002", "004") and _matches(row, HANDLING):
        action = "bốc xếp"
    elif code == "009" and _matches(row, TRANSPORT):
        action = "vận chuyển"
    else:
        return None
    # Do not spread the header to a line with a different, non-empty description.
    match = _ACTION.fullmatch(detail or header)
    if match and match[1] == action:
        return match[2]
    return None


def _issue(row, detail, header, blocked, conflict):
    """Keep only a reason code for the drilldown. Descriptions stay in the reader."""
    if row.group_id is not None:
        return "unrecognized_code"
    if row.invoice_status in (3, 6, 7):
        return "adjustment"
    if type(row.invoice_status) is not int or row.invoice_status not in (0, 1, 2):
        return "status"
    if not row.qty or row.qty < 0 or not row.amount or row.amount < 0:
        return "values"
    if blocked or conflict:
        return "ambiguous"
    if not detail and not header:
        return "no_description"
    return "unmatched"


def classify(rows, catalogue, *, matched_docs=(), spec_documents=None):
    """Prefer direct mappings. Multiple or conflicting cargo hints prevent inference."""
    targets = {}
    occurrences = Counter()
    names = {"container", "cont", "đá", "thép", "ngô", "gạo", "urê", "kali", "đạm"}
    for item_id, code, name in catalogue:
        label = clean(name)
        occurrences[label] += 1
        if TARGETS.get(label) == (item_id, code):
            targets[label] = (item_id, name.strip())
        if label and label not in {"xe", "điện", "nước", "thiết bị"}:
            names.add(label)
    targets = {name: value for name, value in targets.items() if occurrences[name] == 1}
    names.update(TARGETS)
    tokens = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")\b")
    output = []
    for _, parts in groupby(rows, key=lambda r: r.doc):
        group = list(parts)
        header = clean(group[0].header_description)
        details = [clean(r.detail_description) for r in group]
        # A separate URE group would invalidate this spelling of UREA.
        if not occurrences["ure"] and _URE_HEADER.fullmatch(header):
            header = header.replace(" ure ", " urea ", 1)
        hints = set()
        blocked = False
        choices = []
        for row, detail in zip(group, details):
            choice = _explicit(row)
            if isinstance(choice, str):
                choice = (*targets[choice], "alias") if choice in targets else None
            if choice and choice[0] is not None:
                hints.add(clean(choice[1]))
            elif row.group_id is not None:
                blocked = True
            choices.append(choice)
        companions = set()
        candidate = None
        cargo_details = details
        if not blocked and any(c is None for c in choices):
            companions = _container_services(group, header, details, choices)
            cargo_details = [_cargo_detail(r, text, companions) for r, text in zip(group, details)]
            candidate = invoice_label(group, header, details)
            # Only the fully matched rental heading describes a service named
            # like a cargo. Only the verified stuffing template uses semicolons
            # to separate steps. All other text still participates in checks.
            scan_header = "" if candidate == "đá rời" else header
            if candidate == "cont" and group[0].service == 1838:
                cargo_details = [text.replace(";", " ") for text in cargo_details]
            for text in [scan_header, *cargo_details]:
                hints.update("cont" if t == "container" else t for t in tokens.findall(text))
                # The ore freight template has contractual boilerplate after the route.
                description = text.partition(" theo hợp đồng")[0] if _ORE_ROUTE.match(text) else text
                if _EXCEPTION.search(text) or _MIXED.search(description):
                    blocked = True
                    break
        for row, choice, detail, cargo_detail in zip(group, choices, details, cargo_details):
            conflict = len(hints) > 1
            if choice is None and not blocked:
                # Zero-value transport notes may support a match but never receive a cargo.
                label = candidate if _positive(row) else None
                if not label:
                    label = "cont" if row.service in companions else _infer(row, header, cargo_detail)
                if label in targets and hints <= {label}:
                    choice = (*targets[label], "inferred")
                elif label and hints - {label}:
                    conflict = True
            issue = _issue(row, detail, header, blocked, conflict) if choice is None else None
            # An edited description or unrecognized item ID invalidates a manual
            # confirmation. Neither description is retained by the report.
            evidence = None
            if not choice:
                evidence = hashlib.sha256(json.dumps([
                    row.group_id, row.group_code, row.group_name, row.header_description, row.detail_description,
                ], ensure_ascii=False, default=str).encode()).hexdigest()
            output.append(SalesLine(*(getattr(row, key) for key in _FIELDS),
                                    *(choice or (None, "", None)), issue, row.doc in matched_docs,
                                    spec_documents.get(row.doc) if spec_documents else None, evidence))
    return output
