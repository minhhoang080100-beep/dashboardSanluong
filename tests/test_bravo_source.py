"""Exercise the shared Bravo reader only through an in-memory ODBC double."""
from itertools import cycle
from datetime import date, datetime, timezone
import sys
from types import SimpleNamespace
from unittest.mock import ANY, Mock, call

import pytest

from backend.bravo import source
from scripts.bravo_revenue import source as offline


class FakeODBCError(Exception):
    pass


@pytest.fixture
def odbc(monkeypatch):
    # 01:00 on 1 December in Vietnam, still November in UTC.
    instant = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)
    monkeypatch.setattr(source, "datetime", SimpleNamespace(now=instant.astimezone))
    monkeypatch.setenv("BRAVO_SERVER", "test.invalid,123")
    monkeypatch.setenv("BRAVO_USER", "reader")
    monkeypatch.setenv("BRAVO_PASSWORD", "synthetic};value")
    for name in ("BRAVO_DRIVER", "DB_DRIVER"):
        monkeypatch.delenv(name, raising=False)

    def prompt(*args):
        pytest.fail("Unattended jobs must not prompt for credentials")

    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(source.getpass, "getpass", prompt)
    connect = Mock()
    connection = connect.return_value
    connection.execute.return_value.fetchval.return_value = "B10_CangNgheTinh_Data"
    connection.cursor.return_value.fetchall.side_effect = cycle([[(2117, "CO", "Cont")], []])
    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(connect=connect, Error=FakeODBCError))
    return connect


def test_shared_reader_checks_database_before_reading(odbc):
    assert offline.read_sales is source.read_sales
    assert source.read_sales(2024, 2, unattended=True) == []
    odbc.assert_called_once_with(ANY, autocommit=True, readonly=True, timeout=10)
    dsn = odbc.call_args.args[0]
    assert dsn.startswith("DRIVER={ODBC Driver 18 for SQL Server};")
    assert "SERVER={tcp:test.invalid,123};DATABASE=B10_CangNgheTinh_Data;" in dsn
    assert "UID={reader};PWD={synthetic}};value};" in dsn
    assert "ApplicationIntent=ReadOnly;Encrypt=yes;TrustServerCertificate=no;" in dsn
    conn = odbc.return_value
    assert conn.timeout == 30
    assert conn.execute.call_args_list[0].args == ("SELECT DB_NAME()",)
    cursor = conn.cursor.return_value
    assert cursor.execute.call_args_list == [
        call(source.CATALOGUE_SQL), call(source.SALES_SQL, date(2024, 1, 1), date(2024, 3, 1))]
    assert "h.DocDate >= ? AND h.DocDate < ?" in source.SALES_SQL
    cursor.close.assert_called_once_with()
    conn.close.assert_called_once_with()


def test_only_document_search_reads_verified_number_and_serial(odbc, monkeypatch):
    def header(doc, number, attachment, serial="  Ab-1/2_3.4 "):
        return SimpleNamespace(doc=doc, doc_no=number, attachment_no=attachment, doc_serial=serial)

    rows = [header(1, "000724", "724"), header(2, "724", "0000724"),
            header(3, "724", "725"), header(4, None, "724"), header(5, "724", None),
            header(6, "724 ", "724"), header(7, "724", "724.0"), header(8, "724", "724", None),
            header(9, "724", "724", "AB1/2_3.4"), header(10, "724", "724", "AB-1/2_3.5"),
            header(11, "0724", "+724"), header(12, "７２４", "724"), header(13, "1724", "1724")]
    cursor = odbc.return_value.cursor.return_value
    cursor.fetchall.side_effect = [[], rows]
    classify = Mock(return_value=[])
    monkeypatch.setattr(source, "classify", classify)
    source.read_sales(2024, 2, unattended=True, document=source.document_key("00724", "ab-1/2_3.4"))
    sql, start, end = cursor.execute.call_args.args
    assert (start, end) == (date(2024, 1, 1), date(2024, 3, 1))
    assert "h.DocSerialNo AS doc_serial" in sql and "DocSerialNo" not in source.SALES_SQL
    assert "h.DocNo AS doc_no" in sql and "h.AtchDocNo AS attachment_no" in sql
    assert "724" not in sql and "AB-1" not in sql
    classify.assert_called_once_with(rows, [], matched_docs={1, 2})


def test_editor_reads_only_verified_document_pairs_without_a_lookup_filter(odbc, monkeypatch):
    rows = [SimpleNamespace(doc=i, doc_no=number, attachment_no=attachment, doc_serial=serial)
            for i, (number, attachment, serial) in enumerate((
                ("000724", "724", " Qa/26 "), ("123", "999", "QA/26"),
                ("123", "123", "free text"), ("123", "123", None), (None, "724", "A"),
            ))]
    cursor = odbc.return_value.cursor.return_value
    cursor.fetchall.side_effect = [[], rows]
    classify = Mock(return_value=[])
    monkeypatch.setattr(source, "classify", classify)
    source.read_sales(2024, 2, unattended=True, spec_details=True)
    sql = cursor.execute.call_args.args[0]
    assert "h.DocSerialNo AS doc_serial" in sql and "724" not in sql
    classify.assert_called_once_with(rows, [], spec_documents={0: ("724", "QA/26")})


@pytest.mark.parametrize("year,first,last,stop", [
    (2024, 2, 2, date(2024, 3, 1)),
    (2025, 10, 12, date(2026, 1, 1)),
    (2026, 9, 11, date(2026, 12, 1)),
    (2026, 12, 12, date(2026, 12, 2)),
])
def test_dates_bounded_by_vietnam_today(odbc, year, first, last, stop):
    source.read_sales(year, last, first_month=first, unattended=True, timeout_seconds=18)
    conn = odbc.return_value
    assert conn.timeout == 18
    assert conn.cursor.return_value.execute.call_args_list == [
        call(source.CATALOGUE_SQL), call(source.SALES_SQL, date(year, first, 1), stop)]


@pytest.mark.parametrize("year,first,last", [
    (True, 1, 1), (2024, True, 1), (2024, 1, True), (2024, 1.0, 2),
    (2024, 0, 4), (2024, 3, 2), (2024, 1, 13), (2024, 1, "2"), (2027, 1, 1)
])
def test_invalid_period_stops_before_prompts_or_connection(odbc, year, first, last):
    with pytest.raises(ValueError):
        source.read_sales(year, last, first_month=first)
    odbc.assert_not_called()


@pytest.mark.parametrize("timeout", [True, 0, 31, 1.5, None])
def test_timeout_is_bounded(odbc, timeout):
    with pytest.raises(ValueError):
        source.read_sales(2024, 2, timeout_seconds=timeout)
    odbc.assert_not_called()


@pytest.mark.parametrize("name", ["BRAVO_USER", "BRAVO_SERVER", "BRAVO_PASSWORD"])
def test_missing_process_credential_fails_without_prompting(odbc, monkeypatch, name):
    monkeypatch.delenv(name)
    with pytest.raises(ValueError, match="Thiếu thông tin"):
        source.read_sales(2024, 2, unattended=True)
    odbc.assert_not_called()


def test_driver_priority_and_restriction(odbc, monkeypatch):
    monkeypatch.setenv("DB_DRIVER", "ODBC Driver 17 for SQL Server")
    source.read_sales(2024, 1, unattended=True)
    assert odbc.call_args.args[0].startswith("DRIVER={ODBC Driver 17 for SQL Server};")
    monkeypatch.setenv("BRAVO_DRIVER", "ODBC Driver 18 for SQL Server")
    source.read_sales(2024, 1, unattended=True)
    assert odbc.call_args.args[0].startswith("DRIVER={ODBC Driver 18 for SQL Server};")
    monkeypatch.setenv("BRAVO_DRIVER", "Other driver")
    with pytest.raises(ValueError, match="ODBC Driver"):
        source.read_sales(2024, 1, unattended=True)
    assert odbc.call_count == 2


def test_wrong_database_never_opens_sales_cursor(odbc):
    conn = odbc.return_value
    conn.execute.return_value.fetchval.return_value = "another_database"
    with pytest.raises(ValueError, match="phạm vi"):
        source.read_sales(2024, 2, unattended=True)
    conn.execute.assert_called_once_with("SELECT DB_NAME()")
    conn.cursor.assert_not_called()
    conn.close.assert_called_once_with()


@pytest.mark.parametrize("error,code", [(("HYT00", "sensitive diagnostic"), "HYT00"),
                                         (("sensitive diagnostic",), "ODBC")])
def test_query_failure_closes_both_handles_and_keeps_only_sqlstate(odbc, error, code):
    conn = odbc.return_value
    cursor = conn.cursor.return_value
    cursor.execute.side_effect = FakeODBCError(*error)
    with pytest.raises(RuntimeError) as exc:
        source.read_sales(2024, 2, unattended=True)
    assert str(exc.value) == f"Không đọc được Bravo (SQLSTATE {code})."
    cursor.close.assert_called_once_with()
    conn.close.assert_called_once_with()
