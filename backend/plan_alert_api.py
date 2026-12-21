"""In-app plan monitoring. Decisions always come from server-side approved plans."""
import asyncio
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
import logging
import os
import re

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

if __package__:
    from . import plan_alerts as ledger, plan_alert_monitor as monitor
    from .control_api import _default_store, get_store, require_user
    from .integration import get_reporting
    from .reporting import reporting_service
else:
    import plan_alerts as ledger, plan_alert_monitor as monitor
    from control_api import _default_store, get_store, require_user
    from integration import get_reporting
    from reporting import reporting_service


log = logging.getLogger(__name__)
router = APIRouter(prefix='/api/plan-alerts', tags=['Cảnh báo kế hoạch'])


class Payload(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Action(Payload):
    id: int = Field(strict=True, ge=1, le=2**63 - 1)
    version: int = Field(strict=True, ge=1, le=2**63 - 1)


class Remedy(Action):
    cause: str = Field(min_length=1, max_length=500)
    remedy: str = Field(min_length=1, max_length=1000)
    expected_tons: Decimal | None = Field(None, ge=0, le=10**12, decimal_places=3, allow_inf_nan=False)
    due_date: date

    @field_validator('due_date', mode='before')
    @classmethod
    def date_only(cls, value):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise ValueError('Cần nhập ngày theo dạng YYYY-MM-DD.')
        return value


class Config(Payload):
    revision: int = Field(strict=True, ge=1, le=2**63 - 1)
    warning: int = Field(strict=True, ge=2, le=99)
    critical: int = Field(strict=True, ge=1, le=98)
    response_hours: int = Field(strict=True, ge=1, le=168)

    @field_validator('critical')
    @classmethod
    def ordered(cls, value, info):
        if value >= info.data.get('warning', 100):
            raise ValueError('Ngưỡng đỏ phải thấp hơn ngưỡng cam.')
        return value


def _run(store, service, job):
    try:
        monitor.run(store, service, job)
    except Exception as exc:
        log.error('Plan alert cycle interrupted (%s)', type(exc).__name__)


def _tick():
    try:
        store = _default_store()
        _run(store, reporting_service, monitor.reserve(store))
    except Exception as exc:
        log.error('Cannot start plan alert cycle (%s)', type(exc).__name__)


async def _watch():
    while True:
        await asyncio.to_thread(_tick)
        await asyncio.sleep(300)


@asynccontextmanager
async def lifespan(app):
    # Explicit control storage only. Embedded/test apps can inject their own
    # dependencies and check on demand without touching the default database.
    enabled = os.getenv('DASHBOARD_STATE_PATH') and not hasattr(app.state, 'control_store')
    task = asyncio.create_task(_watch()) if enabled else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _result(response, store, user):
    response.headers['Cache-Control'] = 'private, no-store'
    return ledger.snapshot(store, user)


def _schedule(tasks, store, service, admin=None):
    job = monitor.reserve(store, force=admin is not None, user=admin)
    if job:
        tasks.add_task(_run, store, service, job)


@router.get('')
def list_alerts(response: Response, tasks: BackgroundTasks, user=Depends(require_user),
                store=Depends(get_store), service=Depends(get_reporting)):
    _schedule(tasks, store, service)
    return _result(response, store, user)


@router.post('/check')
def check(payload: Payload, response: Response, tasks: BackgroundTasks, user=Depends(require_user),
          store=Depends(get_store), service=Depends(get_reporting)):
    _schedule(tasks, store, service, user)
    return _result(response, store, user)


@router.post('/settings')
def settings(payload: Config, response: Response, tasks: BackgroundTasks, user=Depends(require_user),
             store=Depends(get_store), service=Depends(get_reporting)):
    ledger.change_settings(store, user, payload)
    _schedule(tasks, store, service, user)
    return _result(response, store, user)


@router.post('/read')
def read(payload: Action, response: Response, user=Depends(require_user), store=Depends(get_store)):
    ledger.respond(store, user, 'read', payload)
    return _result(response, store, user)


@router.post('/acknowledge')
def acknowledge(payload: Action, response: Response, user=Depends(require_user), store=Depends(get_store)):
    ledger.respond(store, user, 'acknowledge', payload)
    return _result(response, store, user)


@router.post('/plan')
def plan(payload: Remedy, response: Response, user=Depends(require_user), store=Depends(get_store)):
    ledger.respond(store, user, 'plan', payload)
    return _result(response, store, user)
