"""SmartTOS report login recovery, without a real database."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock, PropertyMock

import pytest

from backend import database as db, repository as repo


@pytest.fixture
def clock(monkeypatch):
    for key in ("DB_SERVER", "DB_USERNAME", "DB_PASSWORD"):
        monkeypatch.setattr(db.settings, key, "private-value")
    monkeypatch.setattr(db.settings, "DB_CONNECT_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(db.settings, "DB_QUERY_TIMEOUT_SECONDS", 20)
    monkeypatch.setattr(repo, "_next_retry_at", 0.0)
    t = [100.0]
    monkeypatch.setattr(repo, "perf_counter", lambda: t[0])
    monkeypatch.setattr(repo, "sleep", lambda seconds: t.__setitem__(0, t[0] + seconds))
    return t


def run():
    return repo.DashboardRepository()._execute_query("SELECT ?", (42,))


@pytest.mark.parametrize("state", ["HYT00", "HYT01", "08001"])
def test_recovered_login_reads_once_and_closes(monkeypatch, clock, state, caplog):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.description = [("answer",)]
    cursor.fetchmany.side_effect = [[(42,)], []]
    calls = []

    def connect(_dsn, *, timeout, autocommit):
        assert autocommit
        calls.append(timeout)
        if len(calls) == 1:
            clock[0] += 5
            raise db.pyodbc.Error(state, "Login timeout expired PWD=private-value")
        return connection

    monkeypatch.setattr(db.pyodbc, "connect", connect)
    assert run() == [{"answer": 42}]
    assert calls == [5, 2]
    assert connection.timeout == 20
    cursor.execute.assert_called_once_with("SELECT ?", (42,))
    cursor.close.assert_called_once()
    connection.close.assert_called_once()
    assert "private-value" not in caplog.text


@pytest.mark.parametrize("state,message", [
    ("28000", "Login failed for user"),
    ("08001", "SSL Provider: certificate verify failed, timeout expired"),
    ("08001", "Client unable to establish connection"),
    ("08001", "TCP Provider: connection refused"),
    ("42000", "Permission denied"),
    ("IM002", "Driver not configured"),
])
def test_non_timeout_errors_do_not_retry(monkeypatch, clock, state, message):
    connect = Mock(side_effect=db.pyodbc.Error(state, message))
    monkeypatch.setattr(db.pyodbc, "connect", connect)
    with pytest.raises(db.DatabaseUnavailable):
        run()
    connect.assert_called_once()


def test_query_timeout_does_not_reconnect(monkeypatch, clock):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.execute.side_effect = db.pyodbc.Error("HYT00", "Query timeout expired")
    connect = Mock(return_value=connection)
    monkeypatch.setattr(db.pyodbc, "connect", connect)
    with pytest.raises(db.DatabaseQueryError):
        run()
    connect.assert_called_once()
    cursor.execute.assert_called_once()
    connection.close.assert_called_once()


def test_timeout_configuring_an_open_connection_closes_without_retry(monkeypatch, clock):
    connection = Mock()
    type(connection).timeout = PropertyMock(
        side_effect=db.pyodbc.Error("HYT00", "Statement attribute timeout expired")
    )
    connect = Mock(return_value=connection)
    monkeypatch.setattr(db.pyodbc, "connect", connect)
    with pytest.raises(db.DatabaseUnavailable):
        run()
    connect.assert_called_once()
    connection.close.assert_called_once()


def test_slow_wakeup_cancels_extra_login(monkeypatch, clock):
    connect = Mock(side_effect=db.pyodbc.Error("HYT01", "Login timeout expired"))
    monkeypatch.setattr(db.pyodbc, "connect", connect)
    monkeypatch.setattr(repo, "sleep", lambda delay: clock.__setitem__(0, clock[0] + 8))
    with pytest.raises(db.DatabaseConnectTimeout):
        run()
    connect.assert_called_once()


@pytest.mark.parametrize("elapsed,query,expected", [
    (5, 20, [5, 2]), (6.5, 20, [5, 1]), (7, 20, [5]), (5, 30, [5]),
])
def test_bounded_failure_never_returns_empty_data(monkeypatch, clock, elapsed, query, expected):
    monkeypatch.setattr(db.settings, "DB_QUERY_TIMEOUT_SECONDS", query)
    calls = []

    def timeout(_dsn, **kwargs):
        calls.append(kwargs["timeout"])
        clock[0] += elapsed
        raise db.pyodbc.Error("HYT00", "Login timeout expired")

    monkeypatch.setattr(db.pyodbc, "connect", timeout)
    with pytest.raises(db.DatabaseUnavailable) as error:
        run()
    assert error.value.code == "DATABASE_UNAVAILABLE"
    assert calls == expected


def test_competing_reads_and_browser_retry_share_limit(monkeypatch, clock):
    start = Barrier(4)
    calls = []

    def fail(_dsn, *, timeout, autocommit):
        calls.append(timeout)
        raise db.pyodbc.Error("08001", "Login timeout expired")

    def read(_):
        start.wait(timeout=5)
        with pytest.raises(db.DatabaseUnavailable):
            run()

    monkeypatch.setattr(db.pyodbc, "connect", fail)
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(read, range(4)))
    assert sorted(calls) == [2, 5, 5, 5, 5]
    clock[0] += 0.5
    with pytest.raises(db.DatabaseUnavailable):
        run()
    assert len(calls) == 6
    clock[0] += 15
    with pytest.raises(db.DatabaseUnavailable):
        run()
    assert calls[-2:] == [5, 2]
