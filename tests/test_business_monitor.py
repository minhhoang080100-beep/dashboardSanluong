"""No network or customer data needed for the Bravo lifespan checks."""
import asyncio
from types import SimpleNamespace

from backend import business_monitor as monitor


def test_requires_enabled_interval_and_production_storage(monkeypatch, tmp_path):
    app = SimpleNamespace(state=SimpleNamespace())
    for key in ("BRAVO_USER", "BRAVO_PASSWORD", "BRAVO_SERVER"):
        monkeypatch.setenv(key, "test")
    monkeypatch.setenv("DASHBOARD_STATE_PATH", str(tmp_path / "db"))
    monkeypatch.setenv("DASHBOARD_BUSINESS_FILE", str(tmp_path / "report.json"))
    monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES", "30")
    monkeypatch.delenv("DASHBOARD_BRAVO_BACKGROUND", raising=False)
    assert monitor.enabled(app)
    app.state.control_store = object()
    assert not monitor.enabled(app)
    del app.state.control_store
    monkeypatch.setenv("DASHBOARD_BRAVO_BACKGROUND", "0")
    assert not monitor.enabled(app)
    monkeypatch.setenv("DASHBOARD_BRAVO_BACKGROUND", "1")
    for value in ("", "0", "invalid", "1", "1600"):
        monkeypatch.setenv("DASHBOARD_BRAVO_REFRESH_MINUTES", value)
        assert not monitor.enabled(app)


def test_first_check_at_start_without_any_browser_uses_existing_refresh(monkeypatch):
    async def trial():
        event = asyncio.Event()
        loop = asyncio.get_running_loop()
        calls = []
        def refresh(data):
            calls.append(data)
            loop.call_soon_threadsafe(event.set)
            return data, "current"
        monkeypatch.setattr(monitor, "enabled", lambda app: True)
        monkeypatch.setattr(monitor.refresh, "_existing", lambda: "active")
        monkeypatch.setattr(monitor.refresh, "refresh_if_due", refresh)
        async with monitor.lifespan(None):
            await asyncio.wait_for(event.wait(), timeout=3)
        assert calls == ["active"]
    asyncio.run(trial())


def test_background_error_does_not_stop_dashboard_or_leak_source(monkeypatch, caplog):
    def bad_read():
        raise RuntimeError("sensitive-source")
    monkeypatch.setattr(monitor.refresh, "_existing", bad_read)
    assert monitor.check() == "failed"
    assert "sensitive-source" not in caplog.text
