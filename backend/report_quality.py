"""Receipt-level checks for the production dashboard. Never impute a weight."""

from collections import Counter
from decimal import Decimal
from heapq import nsmallest

MAX_REVIEW_ROWS = 500


def _positive(value):
    return value is not None and Decimal(str(value)) > 0


def receipt_issues(row):
    """Return reasons for review, not mutually exclusive rejection reasons."""
    issues = []
    if row.get("over_dwt_count"):
        issues.append("over_dwt")
    if row.get("zero_weight_positive_count"):
        issues.append("zero_weight")
    if row.get("missing_weight_count") and _positive(row.get("quantity")):
        issues.append("missing_weight")
    if not row["mass_unit_known"]:
        issues.append("unknown_unit")
    if row.get("negative_value_count"):
        issues.append("negative")
    if row.get("missing_quantity_count"):
        issues.append("missing_quantity")
    if row.get("unresolved_teu_count"):
        issues.append("unknown_size" if row.get("unknown_size_count") else "invalid_quantity_unit")
    if row.get("customer_name") == "Chưa xác định" or row.get("customer_id") in (None, "", "0", 0):
        issues.append("unknown_customer")
    return issues


def receipt_note(row, issues):
    """Point to the supporting record to check, without guessing a value."""
    if not issues:
        return None
    unit = (row.get("unit_code") or "").strip().upper()
    quantity_unit = (row.get("quantity_unit") or "").strip().upper()
    notes = []
    if "over_dwt" in issues:
        notes.append("Đối chiếu DWT hồ sơ tàu, phiếu cân và đơn vị khối lượng.")
    if "unknown_size" in issues or "invalid_quantity_unit" in issues:
        notes.append("Kiểm tra cỡ và đơn vị trên bảng kê container trước khi tính TEU.")
    if "unknown_unit" in issues:
        if quantity_unit == "TAN" and _positive(row.get("quantity")):
            notes.append("Số lượng ghi TAN, cột khối lượng dùng đơn vị khác. Đối chiếu phiếu cân.")
        elif unit == "GIO" and row.get("quantity") == 0 and row.get("native_weight") == 0:
            notes.append("Cả hai cột bằng 0. Kiểm tra đây có phải dòng chờ của ca.")
        elif unit == "GIO" and quantity_unit == "XE":
            notes.append("Kiểm tra đơn vị giờ đi kèm số xe và phiếu cân gốc.")
        else:
            notes.append("Cần phiếu cân hoặc căn cứ quy đổi đã duyệt để tính tấn.")
    if "zero_weight" in issues or "missing_weight" in issues:
        if quantity_unit in {"GIO", "VỎ BỊCH"}:
            notes.append("Kiểm tra công việc phụ và phạm vi ghi nhận tấn.")
        else:
            notes.append("Đối chiếu khối lượng với chứng từ gốc.")
    if "unknown_customer" in issues:
        notes.append("Thiếu mã khách trên phiếu." if row.get("customer_id") in (None, "", "0", 0)
                     else "Có mã khách. Kiểm tra tên trong danh mục cùng xí nghiệp.")
    return " ".join(notes) or None


def receipt_review(rows):
    counts = Counter()
    total = 0
    over_dwt_tonnage = Decimal(0)

    def flagged():
        nonlocal total, over_dwt_tonnage
        for row in rows:
            # An aggregate is not a receipt. Never compare a summed weight
            # against the vessel's DWT or attach it to an individual code.
            if row.get("id") is None:
                continue
            issues = receipt_issues(row)
            if not issues:
                continue
            total += 1
            counts.update(issues)
            if "over_dwt" in issues:
                over_dwt_tonnage += row["tonnage"]
            priority = (0 if "over_dwt" in issues else
                        1 if "unknown_size" in issues or "invalid_quantity_unit" in issues else
                        2 if "missing_weight" in issues or "zero_weight" in issues else 3)
            key = (priority, -abs(row["tonnage"] or 0), row["terminal_id"], str(row["id"]))
            yield key, row, issues

    # Count all matches while bounding both payload and intermediate storage.
    samples = []
    for _, row, issues in nsmallest(MAX_REVIEW_ROWS, flagged(), key=lambda item: item[0]):
        samples.append({
            **{key: row.get(key) for key in ("terminal_id", "terminal_name", "operation_code",
                                             "cargo_name", "unit_code", "unit_id", "quantity_unit")},
            **{key: float(row[key]) if row.get(key) is not None else None
               for key in ("native_weight", "tonnage", "vessel_dwt", "quantity")},
            "operation_day": row["operation_day"].isoformat(), "id": str(row["id"]),
            "voyage_id": row.get("vessel_id"), "issues": issues,
            "review_note": receipt_note(row, issues),
        })
    return {"total": total, "truncated": total > len(samples), "counts": dict(counts),
            "over_dwt_tonnage": float(over_dwt_tonnage), "rows": samples}
