"""Assess an approved throughput plan at a closed Vietnam day, without side effects."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import math
import re

if __package__:
    from .control_store import TERMINALS, milestone_pace, tonnage_hold
else:
    from control_store import TERMINALS, milestone_pace, tonnage_hold


_VIETNAM = timezone(timedelta(hours=7))
_TEST = re.compile(r"^TEST(?:[-\s]|$)", re.IGNORECASE)
_COMPLETE = {"ready", "empty"}


def _number(value):
    number = Decimal(str(value))
    if not number.is_finite() or number < 0 or not math.isfinite(float(number)):
        raise ValueError("Số liệu chưa hợp lệ.")
    return number


def _stale(meta, through):
    cache = meta.get("cache", {})
    if (meta.get("status", "ok") not in {"ok", "empty"} or meta.get("stale")
            or meta.get("incomplete_period") or cache.get("status") == "stale"
            or cache.get("snapshot_expires_in_seconds", 1) <= 0):
        return True
    # A disabled cache still delivers a fresh SQL read on a miss.
    if cache.get("ttl_seconds") == 0 and cache.get("status") not in {"miss", "coalesced"}:
        return True
    if cache.get("ttl_seconds") and cache.get("age_seconds", 0) >= cache["ttl_seconds"]:
        return True
    # latest_operation_at is the last movement, not the time of the SQL read.
    if meta.get("source_read_at") is not None:
        read_at = datetime.fromisoformat(meta["source_read_at"].replace("Z", "+00:00"))
        return read_at.tzinfo is None or read_at.astimezone(_VIETNAM).date() <= through
    return False


def _quality_reason(meta):
    """Only tonnage issues block throughput. TEU coverage is independent."""
    coverage = meta.get("metric_coverage", {}).get("tonnage", {})
    issues = meta.get("review", {}).get("counts", {})
    hold = tonnage_hold(meta)
    if hold:
        return hold
    if issues.get("over_dwt"):
        return "Đối chiếu phiếu vượt trọng tải tàu với hồ sơ tàu và phiếu cân."
    if issues.get("zero_weight") or coverage.get("missing_weight_rows"):
        return "Đối chiếu phiếu thiếu khối lượng hoặc ghi 0 tấn với chứng từ cân."
    if coverage.get("excluded_native_rows"):
        return "Xác nhận đơn vị khối lượng của các dòng chưa quy đổi sang tấn."
    if coverage.get("status", "ready") not in _COMPLETE:
        return "Kiểm tra các phiếu chưa đủ dữ liệu tính tấn."
    return None


def _schedule(plans, start, end):
    schedules = []
    target = Decimal(0)
    for plan in plans:
        if (plan.get("status") != "approved" or plan.get("is_deleted") or not plan.get("is_current", True)
                or plan["metric"] != "tonnage" or plan["period_start"] != start or plan["period_end"] != end):
            raise ValueError("Kế hoạch chưa được duyệt đúng kỳ.")
        amount = _number(plan["amount_decimal"])
        target += amount
        schedule = {}
        last_day, last_value = "", Decimal(0)
        for row in plan.get("milestones", []):
            day, value = row["date"], _number(row["amount"])
            if (date.fromisoformat(day).isoformat() != day or not start <= day <= end
                    or day <= last_day or not last_value <= value <= amount):
                raise ValueError("Mốc kế hoạch chưa hợp lệ.")
            schedule[day] = value
            last_day, last_value = day, value
        schedules.append(schedule)
    common = set(schedules[0]).intersection(*schedules[1:])
    return target, {day: sum(s[day] for s in schedules) for day in sorted(common)}


def _daily(report, start, through):
    """Count days needing review, including gaps and duplicate or provisional days."""
    wanted = {(start + timedelta(days=i)).isoformat() for i in range((through - start).days + 1)}
    valid, seen = {}, set()
    for row in report.get("daily_history") or []:
        day = row["date"]
        if day not in wanted:
            raise ValueError("Ngày ngoài kỳ.")
        if day in seen:
            valid.pop(day, None)
            continue
        seen.add(day)
        if row.get("tonnage_status") not in _COMPLETE:
            continue
        try:
            value = _number(row.get("tonnage"))
        except (ValueError, InvalidOperation):
            continue
        if row["tonnage_status"] == "empty" and value:
            continue
        valid[day] = value
    return valid, len(wanted) - len(valid)


def _failures(daily, due):
    """Count consecutive misses once per due date, never per polling cycle."""
    total, missed = Decimal(0), 0
    for day in sorted(daily):
        total += daily[day]
        if day in due:
            missed = missed + 1 if total < due[day] else 0
    return missed


def _data(result, reason):
    return {**result, "kind": "data", "reason": reason}


def evaluate(report, item, *, through: date, thresholds=(95, 85)):
    """Use the last due checkpoint for severity and the latest closed day for recovery."""
    result = dict(kind="waiting", level=0, reason="", milestone_date=None, expected=None,
                  actual=None, percent=None, gap=None, target=None, cumulative=None, remaining=None,
                  days_left=None, daily_required=None, failures=0, missing_days=0, provisional=True)
    try:
        plans = item["plans"]
        if any(_TEST.match((plan.get("reference") or "").strip()) for plan in plans):
            return {**result, "kind": "test", "reason": "Kế hoạch thử, không phát cảnh báo điều hành."}
        if not plans or item.get("status") == "missing_plan" or item.get("target") is None:
            return _data(result, "Cần bổ sung kế hoạch đã duyệt của cả hai xí nghiệp.")
        start, end = date.fromisoformat(item["start_date"]), date.fromisoformat(item["end_date"])
        meta = report["meta"]
        filters = meta["filters"]
        terminal = filters["terminal"]
        scope = TERMINALS if terminal == "all" and item["target_source"] == "terminals" else {terminal}
        if (not start <= through <= end or filters["start_date"] != item["start_date"]
                or filters["end_date"] != through.isoformat() or filters["production_scope"] != "nghe_tinh"
                or len(plans) != len(scope) or {plan["terminal"] for plan in plans} != scope):
            return _data(result, "Kiểm tra lại kỳ, ngày chốt và phạm vi xí nghiệp của báo cáo.")
        target, checkpoints = _schedule(plans, item["start_date"], item["end_date"])
        if not target or float(target) != item["target"]:
            return _data(result, "Cần kiểm tra chỉ tiêu sản lượng đã duyệt.")
        days_left = (end - through).days
        result.update(target=float(target), days_left=days_left)
        if _stale(meta, through):
            return _data(result, "Cần cập nhật số liệu sau khi chốt ngày trước khi đánh giá tiến độ.")
        daily, missing = _daily(report, start, through)
        result["missing_days"] = missing
        overview = report["overview"]
        quality = _quality_reason(meta)
        if quality:
            return _data(result, quality)
        if (missing or item.get("provisional") or item.get("status") != "ready" or item.get("actual_status") not in _COMPLETE
                or overview.get("tonnage_status") not in _COMPLETE):
            return _data(result, "Đối soát sản lượng theo ngày và các phiếu thiếu hoặc bất thường trước khi đánh giá.")
        cumulative = _number(overview["total_tonnage"])
        # The source rounds daily totals and the overview separately to three decimals.
        tolerance = Decimal("0.0005") * (len(daily) + 1)
        if (_number(item["actual"]) != cumulative or abs(sum(daily.values()) - cumulative) > tolerance
                or (overview["tonnage_status"] == "empty" and cumulative)):
            return _data(result, "Tổng sản lượng theo ngày lệch báo cáo. Cần đối soát trước khi đánh giá.")
        remaining = max(target - cumulative, Decimal(0))
        result.update(cumulative=float(cumulative), remaining=float(remaining), provisional=False,
                      daily_required=float(remaining / days_left) if days_left else None)

        # At close the approved total supersedes any lower checkpoint on the same date.
        if not days_left:
            checkpoints[item["end_date"]] = target
        if not checkpoints:
            return _data(result, "Hai xí nghiệp cần có mốc lũy kế chung đã duyệt." if len(plans) > 1
                         else "Cần bổ sung mốc lũy kế đã duyệt để đánh giá tiến độ trong kỳ.")
        due = {day: amount for day, amount in checkpoints.items() if day <= through.isoformat()}
        if not due:
            return {**result, "reason": "Chưa đến mốc lũy kế đầu tiên đã duyệt."}
        day = max(due)
        expected = due[day]
        if not days_left:
            actual = cumulative
        else:
            pace = milestone_pace(report, plans[0], plans)
            if pace["status"] != "ready" or pace["milestone_date"] != day:
                return _data(result, "Chưa đối chiếu được mốc lũy kế. Kiểm tra kế hoạch và số liệu ngày.")
            actual = _number(pace["actual"])
        gap = max(expected - actual, Decimal(0))
        result.update(milestone_date=day, expected=float(expected), actual=float(actual), gap=float(gap))
        if not expected:
            return {**result, "reason": "Chỉ tiêu tại mốc bằng 0. Chờ mốc tiếp theo."}
        percent = actual * 100 / expected
        if not math.isfinite(float(percent)):
            raise ValueError("Tỷ lệ ngoài phạm vi.")
        result["percent"] = float(percent)
        if not gap:
            return {**result, "kind": "normal", "reason": "Đã đạt kế hoạch cuối kỳ." if not days_left
                    else "Đã đạt mốc lũy kế."}
        yellow, orange = map(_number, thresholds)
        if not 0 < orange < yellow < 100:
            raise ValueError("Ngưỡng không hợp lệ.")
        level = 3 if percent < orange else 2 if percent < yellow or not days_left else 1
        missed = 1 + _failures(daily, {d: amount for d, amount in due.items() if d < day})
        return {**result, "kind": "production", "level": level, "failures": missed,
                "reason": "Kết thúc kỳ dưới chỉ tiêu đã duyệt." if not days_left else "Chưa đạt mốc lũy kế."}
    except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError, OverflowError):
        return _data(result, "Kiểm tra lại kế hoạch, dữ liệu sản lượng và ngưỡng cảnh báo.")
