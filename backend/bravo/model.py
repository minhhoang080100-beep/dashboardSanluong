"""Revenue pilot. Do not rebalance the SQL results to match the reference."""
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import groupby
from operator import attrgetter

from .tonnage import normalize_unit


ACCOUNTS = {
    "51131": "cl", "51181": "cl", "51132": "bt", "51133": "vp",
    "7111": "other", "71181": "other", "71182": "other",
}
# B10_CangNgheTinh.dbo.B00EInvoiceStatus, EInvoiceStatusKey (not Id).
# IsActive=1, IsPublished=1, IsCancelled=0. An invoice number is not a status.
PUBLISHED = frozenset({1, 2, 3, 6, 7, 8})
_header_values = attrgetter("copies", "booked", "invoice_status", "gross", "subtotal", "vat")
CATEGORIES = {
    "001": "Dịch vụ hàng container", "002": "Bốc xếp",
    "003": "Lưu kho bãi", "004": "Giao nhận, cân hàng", "005": "Cầu bến",
    "007": "Cho thuê phương tiện, thiết bị", "008": "Dịch vụ văn phòng",
    "009": "Dịch vụ ngoài bốc xếp", "010": "Dịch vụ hàng hải", "012": "Dịch vụ khác",
}


def is_published(status):
    return type(status) is int and status in PUBLISHED


def dong(value):
    if value is None or int(value) != value:
        raise ValueError("Số tiền trống hoặc có phần lẻ dưới một đồng. Cần kiểm tra đơn vị.")
    return int(value)


def empty_result():
    return dict(net=0, vat=0, docs=0, lines=0, unknown=0, unmapped=0, adjustments=0,
                nonzero=0, mapped=0, tonQty=0, repeatTons=0, repeatCont=0,
                candidates=0, candidateNet=0, byCode={}, taxMismatch=0, vatDelta=0,
                cargoReview={method: dict(lines=0, net=0, vat=0, tonQty=None)
                             for method in ("alias", "inferred", "service")},
                invoiceStatuses={})


def _accumulate(stats, lines, is_candidate, tax_delta):
    header = lines[0]
    stats["docs"] += 1
    stats["taxMismatch"] += int(tax_delta != 0)
    stats["vatDelta"] += tax_delta
    stats["adjustments"] += int(header.invoice_status in (3, 6))
    # Keep new numeric codes distinct. Unknown codes are never inferred as published.
    code = header.invoice_status
    key = str(code) if type(code) is int and 0 <= code <= 9999 else "?"
    status = stats["invoiceStatuses"].setdefault(key, dict(
        docs=0, lines=0, net=0, vat=0, missingNumbers=0, matchingReferences=0))
    status["docs"] += 1
    number = getattr(header, "invoice_number", None)
    if number is None or not str(number).strip():
        status["missingNumbers"] += 1
        # A matching attachment is evidence for review, never a replacement invoice number.
        status["matchingReferences"] += int(getattr(header, "matching_reference", 0) == 1)
    stats["candidates"] += int(is_candidate)
    repeats = defaultdict(set)
    tonnage = Decimal(0)
    for row in lines:
        amount, tax = dong(row.amount), dong(row.tax)
        key = (row.category or "").strip()
        if key not in CATEGORIES:
            key = "?"
            stats["unknown"] += 1
            stats["unmapped"] += int(amount != 0)
        unit = "c5" if is_candidate else ACCOUNTS[row.account.strip()]
        values = stats["byCode"].setdefault(key, {}).setdefault(unit, [0, 0])
        values[0] += amount
        values[1] += tax
        stats["lines"] += 1
        stats["net"] += amount
        stats["vat"] += tax
        status["lines"] += 1
        status["net"] += amount
        status["vat"] += tax
        if is_candidate:
            stats["candidateNet"] += amount
        if amount:
            stats["nonzero"] += 1
            stats["mapped"] += int(row.commodity is not None)
        uom = normalize_unit(row.uom)
        method = getattr(row, "cargo_source", None)
        if method:
            review = stats["cargoReview"][method]
            review["lines"] += 1
            review["net"] += amount
            review["vat"] += tax
            if uom == "tấn" and row.qty is not None:
                review["tonQty"] = (review["tonQty"] or Decimal(0)) + row.qty
        if uom == "tấn" and row.qty is not None:
            tonnage += row.qty
        if (uom == "tấn" or uom.startswith("cont")) and amount and row.qty and row.qty > 0:
            if row.commodity is not None and row.service is not None:
                repeats[uom, row.commodity, row.qty].add(row.service)
    stats["tonQty"] += tonnage
    repeated_units = {k[0] for k, services in repeats.items() if len(services) > 1}
    stats["repeatTons"] += int("tấn" in repeated_units)
    stats["repeatCont"] += int(any(unit.startswith("cont") for unit in repeated_units))


def _month(rows, diagnostic):
    amounts = (diagnostic or {}).get("c5Gross", [])
    source_counts = Counter(amounts)
    # A candidate must be unique on BOTH sides. Do not match by nearest amount.
    gross_counts = Counter(dong(group[0].gross) for group in rows)
    posted, issued = empty_result(), empty_result()
    excluded = defaultdict(int)
    for group in rows:
        header = group[0]
        if sum(dong(r.amount) for r in group) != dong(header.subtotal):
            raise ValueError("Thành tiền các dòng không khớp với đầu chứng từ.")
        # Compare like with like at full document scope. Only then select revenue accounts.
        discrepancy = sum(dong(r.tax) for r in group) - dong(header.vat)
        included = []
        for r in group:
            account = (r.account or "").strip()
            if account in ACCOUNTS:
                included.append(r)
            else:
                excluded[account or "?"] += dong(r.amount)
        if not included:
            continue
        gross = dong(header.gross)
        candidate = (gross > 0 and source_counts[gross] == gross_counts[gross] == 1
                     and len(group) == len(included)
                     and all(ACCOUNTS[r.account.strip()] == "cl" for r in included))
        _accumulate(posted, included, candidate, discrepancy)
        if is_published(header.invoice_status):
            _accumulate(issued, included, candidate, discrepancy)
    for stats in (posted, issued):
        stats["tonQty"] = float(stats["tonQty"])
        for group in stats["cargoReview"].values():
            if group["tonQty"] is not None:
                group["tonQty"] = float(group["tonQty"])
        if max(abs(stats["net"]), abs(stats["vat"])) >= 2**53:
            raise ValueError("Số tiền vượt độ chính xác hiển thị của trình duyệt.")
    return dict(posted=posted, issued=issued, excluded=dict(excluded),
                c5Count=len(amounts), diag={k: v for k, v in (diagnostic or {}).items() if k != "c5Gross"})


def _group_rows(rows, year, first, last):
    by_month = defaultdict(list)
    docs, lines = set(), set()
    for doc, parts in groupby(rows, key=lambda r: r.doc):
        if doc is None:
            raise ValueError("Thiếu khóa chứng từ khi ghép dòng chi tiết.")
        group = list(parts)
        row = group[0]
        if row.copies != 1 or doc in docs:
            raise ValueError("Khóa chứng từ không duy nhất hoặc sai thứ tự đọc.")
        docs.add(doc)
        if row.booked.year != year or not first <= row.booked.month <= last:
            raise ValueError("Kỳ chứng từ nằm ngoài phạm vi đối chiếu.")
        header = _header_values(row)
        for r in group:
            if (_header_values(r) != header or
                    getattr(r, "matching_reference", 0) != getattr(row, "matching_reference", 0) or
                    getattr(r, "invoice_number", None) != getattr(row, "invoice_number", None)):
                raise ValueError("Thông tin đầu chứng từ không nhất quán giữa các dòng chi tiết.")
            if r.line is None or r.line in lines:
                raise ValueError("Thiếu hoặc trùng dòng chi tiết khi ghép chứng từ.")
            lines.add(r.line)
        by_month[row.booked.month].append(group)
    return by_month


def _pending(by_month, first):
    pending = []
    for m in range(first, max(by_month, default=0) + 1):
        data_month = _month(by_month[m], None)
        if not data_month["posted"]["docs"]:
            raise ValueError(f"Thiếu chứng từ Bravo tháng {m} trong kỳ chưa đối chiếu.")
        pending.append(dict(month=m, **data_month))
    return pending


def pending_months(rows, year, first, last):
    return _pending(_group_rows(rows, year, first, last), first)


def report(rows, reference, diagnostics, year, *, include_provisional=False):
    months = sorted(reference)
    if not months or months != list(range(1, len(months) + 1)) or months[-1] > 12:
        raise ValueError("Cần đủ các tháng liên tiếp từ tháng 1 để đối chiếu lũy kế.")
    diag = {item["month"]: item for item in diagnostics}
    by_month = _group_rows(rows, year, 1, 12 if include_provisional else months[-1])
    result = []
    for m in months:
        data = _month(by_month[m], diag.get(m))
        if not data["posted"]["docs"]:
            raise ValueError(f"Không có dữ liệu doanh thu tháng {m}. Không thể xác nhận lũy kế.")
        result.append(dict(month=m, ref=reference[m], **data))
    data = dict(year=year, months=result, labels=CATEGORIES)
    if include_provisional:
        pending = _pending(by_month, months[-1] + 1)
        if pending:
            data["provisional"] = pending
    return data
