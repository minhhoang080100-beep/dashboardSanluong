"""Closed-day warning thresholds are independent of the full-period progress bar."""
from copy import deepcopy
from datetime import date, timedelta
import json

import pytest

from backend.control_store import throughput_progress_item
from backend.plan_alert_eval import evaluate


START = date(2026, 9, 1)


def day(n):
    return (START + timedelta(days=n-1)).isoformat()


def plan(*marks, terminal="cua_lo", amount="200", reference="KH-09"):
    return dict(terminal=terminal, metric="tonnage", period_type="month", period_key="2026-09",
                period_start=day(1), period_end=day(30), amount_decimal=str(amount),
                status="approved", reference=reference,
                milestones=[dict(date=day(n), amount=str(qty)) for n, qty in marks])


def fixture(quantities, *plans):
    plans = list(plans) or [plan((1, 100))]
    site = "all" if len(plans) > 1 else plans[0]["terminal"]
    source = "terminals" if len(plans) > 1 else "company" if site == "all" else "terminal"
    filters = dict(start_date=day(1), end_date=day(len(quantities)), terminal=site, production_scope="nghe_tinh")
    report = {
        "meta": {"filters": filters},
        "overview": {"tonnage_status": "ready", "total_tonnage": sum(quantities)},
        "daily_history": [dict(date=day(i), tonnage=n, tonnage_status="ready")
                          for i, n in enumerate(quantities, 1)],
    }
    item = throughput_progress_item(plans[0], plans, sum(quantities), "ready", source)
    return report, item


def check(quantities, *plans, **options):
    report, item = fixture(quantities, *plans)
    original = deepcopy((report, item))
    result = evaluate(report, item, through=date.fromisoformat(day(len(quantities))), **options)
    assert (report, item) == original
    json.dumps(result, allow_nan=False)
    return result


@pytest.mark.parametrize("quantity,level", [
    (115, 0), (100, 0), (99.999, 1), (95, 1), (94.999, 2), (85, 2), (84.999, 3), (0, 3)
])
def test_alert_thresholds_and_real_zero(quantity, level):
    result = check([quantity])
    assert result["kind"] == ("production" if level else "normal")
    assert result["level"] == level and result["percent"] == quantity
    assert result["gap"] == pytest.approx(max(100 - quantity, 0))
    assert result["failures"] == int(level > 0)
    assert not result["provisional"]


def test_thresholds_are_configurable():
    assert check([91], thresholds=(90, 80))["level"] == 1
    assert check([79.999], thresholds=(90, 80))["level"] == 3
    assert check([91], thresholds=(80, 90))["kind"] == "data"


def test_closed_milestone_and_current_recovery_have_different_end_dates():
    result = check([50, 40, 65], plan((2, 100), (4, 180)))
    assert result["milestone_date"] == day(2) and result["percent"] == 90
    assert result["actual"] == 90 and result["expected"] == 100 and result["gap"] == 10
    assert result["cumulative"] == 155 and result["remaining"] == 45
    assert result["days_left"] == 27 and result["daily_required"] == pytest.approx(45 / 27)


@pytest.mark.parametrize("marks,kind", [
    ([], "data"), ([(3, 100)], "waiting"), ([(1, 0)], "waiting"),
])
def test_no_implicit_linear_goal_and_no_rounding_up_to_an_alert(marks, kind):
    result = check([1], plan(*marks))
    assert result["kind"] == kind and result["level"] == result["failures"] == 0
    assert result["percent"] is None and result["remaining"] == 199
    assert result["daily_required"] == pytest.approx(199 / 29)


def test_merged_target_uses_only_common_dates_and_requires_both_sources():
    a = plan((1, 10), (2, 30), (3, 90))
    b = plan((2, 70), (4, 85), terminal="ben_thuy")
    result = check([10, 80, 10], a, b)
    assert result["target"] == 400 and result["expected"] == 100
    assert result["milestone_date"] == day(2) and result["actual"] == 90
    assert result["failures"] == 1 and result["level"] == 2
    assert check([10, 10], a, plan((4, 50), terminal="ben_thuy"))["kind"] == "data"
    assert check([10, 10], a, a)["kind"] == "data"


def test_consecutive_misses_only_count_milestones_since_last_success():
    p = plan((1, 10), (2, 30), (3, 50), (5, 80))
    assert check([5, 26, 9, 25], p)["failures"] == 1
    assert check([5, 26, 9, 25, 5, 1], p)["failures"] == 2
    assert check([5, 26, 9, 25, 17], p)["failures"] == 0


@pytest.mark.parametrize("qty,level", [(200, 0), (199, 2), (170, 2), (169.999, 3)])
def test_final_day_uses_approved_goal_even_without_milestones(qty, level):
    result = check([0] * 29 + [qty], plan())
    assert result["level"] == level and result["expected"] == 200
    assert result["days_left"] == 0 and result["daily_required"] is None
    result = check([0] * 29 + [qty], plan((1, 20), (30, 150)))
    assert result["level"] == level and result["expected"] == 200
    assert result["failures"] == (2 if level else 0)


@pytest.mark.parametrize("ref", ["TEST", "test-01", "  Test demo  "])
def test_test_plan_cannot_trigger_real_production_or_data_alerts(ref):
    result = check([0], plan((1, 10)), plan((1, 10), terminal="ben_thuy", reference=ref))
    assert result["kind"] == "test" and result["level"] == 0
    assert check([0], plan((1, 10), reference="TESTING"))["level"] == 3


@pytest.mark.parametrize("mutate", [
    lambda r, i: r["overview"].pop("tonnage_status"),
    lambda r, i: r["overview"].update(total_tonnage=1000),
    lambda r, i: r["overview"].update(tonnage_status="partial"),
    lambda r, i: i.update(actual_status="unavailable"),
    lambda r, i: i.update(provisional=True),
    lambda r, i: r["meta"].update(status="stale"),
    lambda r, i: r["meta"].update(review={"counts": {"over_dwt": 1}}),
    lambda r, i: r["meta"].update(unclassified_tonnage_rows=1),
    lambda r, i: r["meta"].update(negative_tonnage_rows=1),
    lambda r, i: r["meta"].update(review={"counts": {"negative": 1}}),
    lambda r, i: r["meta"].update(review={"counts": {"zero_weight": 1}}),
    lambda r, i: r["meta"].update(metric_coverage={"tonnage": {"status": "partial"}}),
    lambda r, i: r["meta"].update(metric_coverage={"tonnage": {"missing_weight_rows": 1}}),
    lambda r, i: r["meta"].update(metric_coverage={"tonnage": {"excluded_native_rows": 1}}),
    lambda r, i: r["meta"].update(source_read_at="2026-09-02T16:59:59Z"),
    lambda r, i: r["meta"].update(cache={"age_seconds": 60, "ttl_seconds": 60}),
    lambda r, i: r["meta"].update(cache={"status": "stale"}),
    lambda r, i: r["meta"].update(incomplete_period=True),
    lambda r, i: r["meta"]["filters"].update(end_date=day(3)),
    lambda r, i: r["meta"]["filters"].update(production_scope="vietsun"),
    lambda r, i: r["daily_history"].pop(0),
    lambda r, i: r["daily_history"].append(r["daily_history"][0]),
    lambda r, i: r["daily_history"][-1].update(tonnage_status="partial"),
    lambda r, i: r["daily_history"][0].update(tonnage=-1),
    lambda r, i: r["daily_history"][0].update(tonnage=None),
    lambda r, i: r["daily_history"][0].update(tonnage="NaN"),
    lambda r, i: i["plans"][0].update(status="draft"),
    lambda r, i: i["plans"][0].update(is_deleted=True),
])
def test_untrusted_progress_cannot_generate_or_resolve_an_alert(mutate):
    report, item = fixture([1, 2])
    mutate(report, item)
    result = evaluate(report, item, through=date(2026, 9, 2))
    assert result["kind"] == "data" and result["level"] == 0 and result["reason"]
    assert result["provisional"] and result["daily_required"] is None and result["actual"] is None
    json.dumps(result, allow_nan=False)


def test_teu_issues_do_not_block_tonnage_when_read_fresh_without_cache():
    report, item = fixture([95])
    report["meta"].update(cache={"status": "miss", "ttl_seconds": 0, "age_seconds": 0.1},
                          metric_coverage={"teu": {"status": "partial"}},
                          review={"counts": {"unknown_size": 1}})
    result = evaluate(report, item, through=START)
    assert result["level"] == 1 and result["percent"] == 95


def test_closed_day_zero_is_distinct_from_missing_data():
    report, item = fixture([0])
    report["meta"].update(source_read_at="2026-09-01T17:00:00Z")
    report["daily_history"][0]["tonnage_status"] = "empty"
    report["overview"]["tonnage_status"] = item["actual_status"] = "empty"
    result = evaluate(report, item, through=START)
    assert result["level"] == 3 and result["missing_days"] == 0 and result["actual"] == 0
    report["daily_history"] = []
    result = evaluate(report, item, through=START)
    assert result["level"] == 0 and result["missing_days"] == 1 and result["actual"] is None


def test_only_negative_quantity_not_a_negative_tonne():
    report, item = fixture([99])
    report["meta"].update(negative_tonnage_rows=0, review={"counts": {"negative": 1}})
    assert evaluate(report, item, through=START)["level"] == 1
