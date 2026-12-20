"""Keep raw quantities, mass and review reasons consistent across dashboard views."""
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook

from backend.control_store import milestone_pace, plan_progress_rows, throughput_progress_item
from backend.database import DatabaseQueryError
from backend.reporting import ReportingService
from backend.repository import DashboardRepository
from backend.workbook_io import report_workbook
from test_reporting import StubRepository, fact


DAY = date(2026, 9, 12)


def dashboard(*rows):
    return DashboardRepository()._dashboard_from_rows(list(rows), DAY, DAY, "all")


def test_receipt_join_cannot_multiply_tonnes_across_dashboard_and_voyage_views():
    row = fact(1)
    duplicate = dict(row, id=1, native_weight=Decimal("11"))
    repo = StubRepository([row, duplicate])
    with pytest.raises(DatabaseQueryError):
        repo.read_report(DAY, DAY, "all")
    with pytest.raises(DatabaseQueryError):
        repo.get_voyage_detail("cua_lo", 101, DAY, DAY)
    with pytest.raises(DatabaseQueryError):
        repo.read_voyage_lifetime("cua_lo", 101)
    for kind, day in (("fact", 12), ("comparison", 11)):
        repeated = dict(fact(3, day=day), kind=kind, id=None, record_count=2, distinct_receipt_count=1)
        with pytest.raises(DatabaseQueryError):
            dashboard(row, repeated)
    # Same printed code, but a different source or a different receipt ID.
    other = dict(fact(2), operation_code=row["operation_code"])
    assert dashboard(row, other, fact(1, terminal="ben_thuy"))["overview"]["total_tonnage"] == 30


def test_overweight_is_checked_per_receipt_in_tonnes_and_does_not_rewrite_the_source():
    rows = [dict(fact(i, weight="75"), vessel_dwt=100) for i in [1, 2]]
    rows.append(dict(fact(3, weight="125000", unit="KG"), tonne_factor=Decimal(".001"), vessel_dwt=100))
    rows.append(dict(fact(4, weight="500", voyage=None), vessel_dwt=10))
    result = dashboard(*rows)
    assert result["overview"]["total_tonnage"] == 775
    assert result["overview"]["tonnage_status"] == "partial"
    assert result["voyages"][0]["tonnage_status"] == "partial"
    review = result["meta"]["review"]
    assert review["counts"] == {"over_dwt": 1}
    assert review["over_dwt_tonnage"] == 125
    assert review["rows"][0]["native_weight"] == 125000
    assert review["rows"][0]["operation_day"] == str(DAY)
    assert rows[2]["native_weight"] == Decimal("125000")


def test_positive_quantity_with_zero_is_provisional_but_missing_weight_remains_null():
    r1 = fact(1, weight="0", quantity="7")
    assert dashboard(r1)["overview"]["tonnage_status"] == "partial"
    r2 = fact(2, weight=None, quantity="7")
    data = dashboard(r1, r2, fact(3, weight=None, quantity="0"))
    assert data["meta"]["review"]["counts"] == {"zero_weight": 1, "missing_weight": 1}
    assert [r["native_weight"] for r in data["meta"]["review"]["rows"]] == [0, None]
    assert data["meta"]["data_quality"]["empty_unweighed_count"] == 1
    assert data["overview"]["total_tonnage"] == 0


def test_suspect_receipt_does_not_confirm_plans_or_milestones_even_above_target():
    rows = [dict(fact(1, weight="623000"), vessel_dwt=2000),
            dict(fact(2, cargo="40F", quantity="3"), quantity_unit="CAI")]
    service = ReportingService(StubRepository(rows))
    report = service.get_report(DAY, DAY, "cua_lo")
    summary = service.drilldown(report["meta"]["report_id"], terminal="cua_lo")["summary"]
    assert summary["tonnage"] == 623010
    assert summary["tonnage_status"] == "partial"
    assert summary["teu"] is None and summary["teu_status"] == "unavailable"
    period = {"period_type": "custom", "period_key": str(DAY), "period_start": str(DAY),
              "period_end": str(DAY)}
    plan = {"id": 1, "version": 1, "terminal": "cua_lo", "metric": "tonnage",
            "amount": 5000, "amount_decimal": "5000", "milestones": [{"date": str(DAY), "amount": "5000"}]}
    plans = [plan, dict(plan, id=2, metric="teu")]
    for metric in plan_progress_rows(plans, {"cua_lo": summary}):
        assert metric["status"] == "incomplete_actual"
        assert metric["completion_percent"] is None and metric["remaining"] is None
    overview = report["overview"]
    result = throughput_progress_item(period, [plan], overview["total_tonnage"], overview["tonnage_status"], "terminal")
    assert result["provisional"] and not result["achieved"]
    assert result["completion_percent"] is None and result["remaining"] is None
    assert milestone_pace(report, period, [plan])["status"] == "unknown"
    corrected = dashboard(dict(fact(1, weight="623"), vessel_dwt=2000))
    assert milestone_pace(corrected, period, [plan])["status"] == "ready"


@pytest.mark.parametrize("unit", ["GIO", "CAI", None])
def test_teu_requires_container_unit_and_known_size(unit):
    wrong = dict(fact(1, cargo="40F", quantity="3"), quantity_unit=unit)
    unknown = dict(fact(2, cargo="Khác", quantity="1", weight=None), quantity_unit="CONT")
    wood = dict(fact(3, cargo="Gỗ viên nén", quantity="1"), quantity_unit="CONT", teu=99)
    other = dict(fact(4, cargo="Khác", quantity="250", weight="250"),
                 quantity_unit="CAI", manifest_cargo_name="Container")
    result = dashboard(wrong, unknown, wood, other)
    assert result["overview"]["total_teu"] is None
    assert result["overview"]["teu_status"] == "unavailable"
    assert result["meta"]["review"]["counts"] == {"invalid_quantity_unit": 1, "missing_weight": 1, "unknown_size": 2}
    assert result["meta"]["metric_coverage"]["teu"]["container_rows"] == 3
    assert result["overview"]["total_tonnage"] == 270
    mixed = dashboard(wrong, unknown, wood, other, fact(5, cargo="40F", quantity="3"))
    assert mixed["overview"]["total_teu"] == 6
    assert mixed["overview"]["teu_status"] == "partial"
    assert mixed["meta"]["metric_coverage"]["teu"]["missing_quantity_rows"] == 3


def test_zero_quantity_slots_are_preserved_without_implying_a_container_movement():
    empty = dict(fact(1, cargo="40F", quantity="0", weight=None), quantity_unit="GIO")
    actual = fact(2, cargo="20F", quantity="2")
    result = dashboard(empty, actual)
    assert result["overview"]["record_count"] == 2
    assert result["overview"]["total_teu"] == 2 and result["overview"]["teu_status"] == "ready"
    assert result["meta"]["metric_coverage"]["teu"]["container_rows"] == 1
    assert result["meta"]["review"]["total"] == 0
    assert result["meta"]["data_quality"]["empty_unweighed_count"] == 1
    weighed = dict(fact(3, cargo="40F", quantity="0", weight="1"), quantity_unit="CAI")
    missing = dict(fact(4, cargo="40F", quantity=None, weight=None), quantity_unit="GIO")
    mixed = dashboard(empty, actual, weighed, missing)
    assert mixed["overview"]["teu_status"] == "partial"
    assert mixed["meta"]["review"]["counts"] == {"invalid_quantity_unit": 1, "missing_quantity": 1}


@pytest.mark.parametrize(("cargo", "unit"), [("Khác", "CONT"), ("45F", "CONT"), ("20F", "GIO"), ("40E", "CAI")])
def test_empty_container_slots_do_not_invalidate_measured_tonnes(cargo, unit):
    slot = dict(fact(1, cargo=cargo, quantity="0", weight=None), quantity_unit=unit)
    actual = fact(2, cargo="40F", quantity="3", weight="90")
    report = dashboard(slot, actual)
    assert report["overview"]["record_count"] == 2
    assert report["overview"]["total_tonnage"] == 90 and report["overview"]["total_teu"] == 6
    for panel in (report["overview"], report["voyages"][0], report["daily_history"][0]):
        assert panel["tonnage_status"] == panel["teu_status"] == "ready"
    assert report["meta"]["metric_coverage"]["tonnage"] == {
        "status": "ready", "known_rows": 1, "eligible_rows": 1, "empty_container_rows": 1,
        "missing_weight_rows": 0, "excluded_native_rows": 0,
    }
    assert report["meta"]["data_quality"]["missing_weight_count"] == 1
    assert report["meta"]["data_quality"]["empty_unweighed_count"] == 1
    assert report["meta"]["review"]["total"] == 0
    assert slot["native_weight"] is None and slot["tonnage"] is None
    alone = dashboard(slot)
    assert alone["overview"]["total_tonnage"] is None
    assert alone["overview"]["tonnage_status"] == "unavailable"
    assert alone["meta"]["metric_coverage"]["tonnage"]["eligible_rows"] == 0


def test_only_explicit_unused_tonne_slots_are_removed_from_coverage():
    slot = dict(fact(1, cargo="Khác", quantity="0", weight=None), quantity_unit="CONT")
    bulk = fact(2, quantity="0", weight=None)
    unknown = fact(3, cargo="20F", quantity=None, weight=None)
    positive = dict(fact(4, cargo="Khác", quantity="1", weight=None), quantity_unit="CONT")
    kg = dict(fact(5, cargo="20F", quantity="0", weight=None, unit="KG"), tonne_factor=Decimal(".001"))
    invalid = dict(fact(6, cargo="20F", quantity="0", weight=None), quantity_unit=None)
    native = fact(7, cargo="40E", quantity="0", weight=None, unit="M3")
    bad_factor = dict(fact(8, cargo="20F", quantity="0", weight=None), tonne_factor=None)
    report = dashboard(slot, bulk, unknown, positive, kg, invalid, native, bad_factor, fact(9))
    assert report["meta"]["metric_coverage"]["tonnage"] == {
        "status": "partial", "eligible_rows": 6, "known_rows": 1, "empty_container_rows": 1,
        "missing_weight_rows": 5, "excluded_native_rows": 2,
    }
    assert report["meta"]["review"]["counts"]["unknown_size"] == 1
    assert report["meta"]["review"]["counts"]["missing_weight"] == 1
    assert report["overview"]["record_count"] == 9


def test_grouped_previous_period_excludes_only_the_counted_container_slots():
    repo = DashboardRepository()
    previous = dict(fact(1, day=11, weight="40"), id=None, kind="comparison", quantity=None,
                    record_count=3, known_weight_count=1, missing_weight_count=2, empty_container_count=2)
    report = dashboard(fact(2, weight="60"), previous)
    assert report["overview"]["trend_tonnage"] == 50
    coverage = report["meta"]["previous_period"]["metric_coverage"]["tonnage"]
    assert coverage["status"] == "ready" and coverage["empty_container_rows"] == 2
    previous["empty_container_count"] = 1
    incomplete = dashboard(fact(2, weight="60"), previous)
    assert incomplete["overview"]["trend_tonnage"] is None
    assert incomplete["meta"]["previous_period"]["metric_coverage"]["tonnage"]["missing_weight_rows"] == 1
    predicate = repo.quality_columns["empty_container_count"]
    raw, _ = repo._report_query(DAY, DAY, "cua_lo", current_start=DAY, previous_end=DAY)
    grouped, _ = repo._fact_query(DAY, DAY, "cua_lo")
    voyage, _ = repo._operation_query(DAY, DAY, "cua_lo", 1)
    assert f"{predicate} AS empty_container_count" in raw and f"{predicate} AS empty_container_count" in voyage
    assert f"SUM(CAST({predicate} AS bigint)) AS empty_container_count" in raw
    assert f"SUM({predicate}) AS empty_container_count" in grouped


def test_unknown_units_same_label_are_separate_and_kg_requires_consistent_evidence():
    rows = [dict(fact(i, weight=str(i), unit="UNKNOWN"), unit_id=str(10+i)) for i in (1, 2)]
    rows.append(dict(fact(3, unit="KG"), unit_id="1", tonne_factor=Decimal("1")))
    result = dashboard(*rows)
    assert result["overview"]["total_tonnage"] is None
    assert {r["unit_id"]: r["value"] for r in result["native_units"]} == {"11": 1, "12": 2, "1": 10}
    repo = DashboardRepository()
    for sql, _ in (repo._fact_query(DAY, DAY, "all"), repo._operation_query(DAY, DAY, "cua_lo", 1),
                   repo._report_query(DAY, DAY, "all", current_start=DAY, previous_end=DAY)):
        assert "COUNT(cu.unitValue) = COUNT(*)" in sql
        assert "MIN(cu.unitValue) = 0.001" in sql
        assert "t.weightUnitId" in sql and "AS unit_id" in sql
        assert "s.vesselDWT" in sql and "AS over_dwt_count" in sql
        assert "qu.baseUnitCode" in repo.teu_logic and repo.teu_logic in sql
        assert "AS unresolved_teu_count" in sql


def test_each_receipt_uses_its_own_unit_even_on_the_same_voyage():
    mixed = dashboard(fact(1, weight="76"), dict(fact(2, weight="32000", unit="KG"),
                                              tonne_factor=Decimal(".001")), fact(3, weight="400", unit="M3"))
    for group in (mixed["voyages"], mixed["daily_history"], mixed["terminals"]):
        assert len(group) == 1
        assert group[0]["tonnage"] == 108
        assert group[0]["tonnage_status"] == "partial"
    assert mixed["native_units"][0]["value"] == 400
    assert mixed["meta"]["review"]["counts"] == {"unknown_unit": 1}


def test_review_is_bounded_and_terminal_qualified_and_excel_contains_all_reasons():
    rows = [dict(fact(i, customer="0"), customer_name="Chưa xác định") for i in range(1, 503)]
    rows.append(dict(fact(1, terminal="ben_thuy"), vessel_dwt=5, unit_id="9"))
    service = ReportingService(StubRepository(rows))
    result = service.get_report(DAY, DAY, "all")
    review = result["meta"]["review"]
    assert review["total"] == 503 and review["truncated"] and len(review["rows"]) == 500
    assert review["rows"][0]["terminal_id"] == "ben_thuy"
    assert review["rows"][0]["id"] == "1"
    assert review["rows"][1]["id"] == "1"
    assert review["rows"][1]["terminal_id"] == "cua_lo"
    saved = service.export_snapshot(result["meta"]["report_id"])
    book = load_workbook(BytesIO(report_workbook(saved["report"], saved["operations"])))
    sheet = book["Tác nghiệp"]
    assert sheet.max_row == 504
    assert sum(cell.value == "Chưa xác định khách hàng" for cell in sheet["X"]) == 502
    outside = next(cell for cell in sheet["X"] if cell.value == "Vượt DWT khai báo")
    assert sheet.cell(outside.row, 23).value == 5
    assert sheet.cell(outside.row, 22).value == "9"
    assert "DWT" in sheet.cell(outside.row, 25).value
    assert sum(cell.value == "Thiếu mã khách trên phiếu." for cell in sheet["Y"]) == 502
    book.close()


def test_review_instructions_distinguish_missing_customer_and_mixed_units():
    report = dashboard(
        dict(fact(1, customer="53", unit="GÀU"), quantity=117, quantity_unit="TAN", customer_name="Chưa xác định"),
        dict(fact(2, customer="0", unit="GIO", weight="0"), quantity=0),
    )
    by_id = {r["id"]: r for r in report["meta"]["review"]["rows"]}
    assert "Số lượng ghi TAN" in by_id["1"]["review_note"]
    assert "danh mục cùng xí nghiệp" in by_id["1"]["review_note"]
    assert "Cả hai cột bằng 0" in by_id["2"]["review_note"]
    assert "Thiếu mã khách" in by_id["2"]["review_note"]
    assert all(row["tonnage"] is None for row in by_id.values())
    assert report["overview"]["total_tonnage"] is None
