"""Exercise the authenticated alert workflow against temporary SQLite, never live TOS."""
from datetime import datetime, timedelta
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend import plan_alert_monitor as monitor, plan_alerts as ledger
from backend.control_store import ControlStore
from backend.plan_alert_api import router
from backend.berth_scope import BERTH_RULE_VERSION


class Demo:
    def __init__(self, path):
        self.now = datetime(2026, 9, 11, 7, tzinfo=ledger.VN)
        self.store = ControlStore(path, clock=lambda: self.now.timestamp(), session_ttl_seconds=86400,
                                  plan_approval_policy='allow_self')
        self.amounts = {'cua_lo': 96, 'ben_thuy': 90, 'all': 186}
        self.fail, self.partial, self.calls = set(), set(), []
        self.sessions = {}
        with self.store._db(write=True) as db:
            for name, role, site in [('admin','none',None), ('cl','operations','cua_lo'),
                                     ('bt','operations','ben_thuy'), ('kd','business',None),
                                     ('ld','leadership',None), ('observer','none',None)]:
                user = self.store._insert_user(db, name, name, 'admin' if name == 'admin' else 'viewer',
                    [site] if site else ['ben_thuy','cua_lo'], 'disabled-test-only', alert_role=role)
                db.execute('UPDATE users SET must_change_password=0 WHERE id=?', (user['id'],))
                self.sessions[name] = self.store._session(db, db.execute('SELECT * FROM users WHERE id=?', (user['id'],)).fetchone())
        self.admin = self.sessions['admin']['user']
        app = FastAPI()
        app.state.control_store = self.store
        app.state.reporting_service = self
        app.include_router(router)
        self.client = TestClient(app)

    def approve(self, site='cua_lo', marks=((10,100),(15,150)), reference='KH-9', **extra):
        values = dict(period_type='month', month='2026-09', amount='300', reference=reference,
                      terminal=site, metric='tonnage', note='',
                      milestones=[dict(date='2026-09-%02d' % d, amount=str(n)) for d,n in marks])
        draft = self.store.create_plan(self.admin, **{**values, **extra})
        return self.store.approve_plan(self.admin, draft['id'], draft['revision'])

    def get_plan_report(self, *, start_date, end_date, terminal, production_scope):
        self.calls.append((terminal, start_date, end_date, production_scope))
        if terminal in self.fail:
            raise ConnectionError('secret source error')
        values = [self.amounts[terminal]] + [0]*(end_date-start_date).days
        daily = [dict(date=(start_date+timedelta(days=i)).isoformat(),tonnage=n,tonnage_status='ready')
                 for i,n in enumerate(values)]
        if terminal in self.partial:
            daily[-1]['tonnage_status'] = 'partial'
        return dict(meta=dict(status='ok', berth_rule_version=BERTH_RULE_VERSION, source_read_at=self.now.isoformat(),
                              filters=dict(start_date=start_date.isoformat(), end_date=end_date.isoformat(),
                                           terminal=terminal, production_scope=production_scope)),
                    daily_history=daily,overview=dict(total_tonnage=sum(values), tonnage_status='ready'))

    def request(self, who='admin', action='', status=200, **body):
        if who and datetime.fromisoformat(self.sessions[who]['expires_at']) <= self.now:
            with self.store._db(write=True) as db:
                row = db.execute('SELECT * FROM users WHERE username=?',(who,)).fetchone()
                self.sessions[who] = self.store._session(db, row)
        headers = {'Authorization':'Bearer ' + self.sessions[who]['token']} if who else {}
        url = '/api/plan-alerts'
        r = (self.client.post(url+'/'+action, headers=headers, json=body) if action
             else self.client.get(url, headers=headers))
        assert r.status_code == status, r.text[:400]
        if status == 200:
            assert 'no-store' in r.headers['cache-control']
        return r.json()

    def item(self, who='cl', site='cua_lo', period='2026-09'):
        return next(i for i in self.request(who)['items'] if i['terminal']==site and i['period_key']==period)


def ref(item):
    return {k:item[k] for k in ('id','version')}


@pytest.fixture
def demo(tmp_path):
    obj = Demo(tmp_path/'alerts.sqlite3')
    yield obj
    obj.client.close()


def test_scoped_delivery_and_correct_rollup(demo):
    d = demo
    d.approve()
    d.approve('ben_thuy')
    d.request(None, status=401)
    assert not d.calls
    assert d.request('cl')['checking']
    assert len(d.calls) == 3 and all(c[2].day == 10 and c[3] == 'nghe_tinh' for c in d.calls)
    assert len(d.request('cl')['items']) == len(d.request('bt')['items']) == 1
    cl, bt = d.item(), d.item('bt','ben_thuy')
    assert cl['level']==1 and bt['level']==2 and cl['daily_required']==10.2
    company = d.item('kd','all')
    assert company['actual']==186 and company['expected']==200 and company['can_respond']
    assert not d.item('kd')['can_respond'] and not d.item('kd')['unread']
    assert d.request('kd')['unread']==2 and d.request('ld')['unread']==0
    assert d.request('observer')['unread']==0 and not d.item('observer')['can_respond']
    assert len(d.calls)==3
    for role, action, code in [('bt','read',404),('bt','acknowledge',404),('ld','acknowledge',403),
                               ('kd','acknowledge',403),('observer','acknowledge',403)]:
        d.request(role, action, status=code, **ref(cl))
    assert d.request('cl','read',**ref(cl))['unread']==0
    assert d.item('admin')['unread']
    d.request('admin','check')
    assert d.item()=={**cl, 'unread':False}
    assert len(d.calls)==6


def test_response_validation_audit_and_automatic_recovery(demo):
    d = demo
    d.approve()
    d.request()
    initial = d.item()
    d.request('cl','acknowledge', **ref(initial))
    ack = d.item()
    assert ack['status']=='acknowledged' and ack['level']==1 and not ack['response_due']
    d.request('cl','acknowledge',status=409,**ref(initial))
    valid = dict(cause='Tàu đến muộn', remedy='Điều chỉnh ca', expected_tons=20, due_date='2026-09-15', **ref(ack))
    for bad in [dict(cause=' '),dict(due_date='2026-09-10'),dict(due_date=0),dict(expected_tons=-1),
                dict(remedy=''),dict(expected_tons=1.1234),dict(level=0),dict(terminal='all')]:
        d.request('cl','plan',status=422,**{**valid,**bad})
    d.request('cl','plan',**valid)
    assert d.item()['status']=='planned'
    assert d.item()['history'][0]['expected_tons']==20
    d.now += timedelta(days=5)
    d.amounts['cua_lo'] = 165
    d.request()
    closed = d.item()
    assert closed['kind']=='normal' and closed['status']=='resolved' and not closed['unread']
    assert [e['action'] for e in closed['history']]==['resolved','plan','acknowledge','opened']
    d.request('cl','acknowledge',status=409,**ref(closed))
    with d.store._db(write=True) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute('DELETE FROM alert_events')


def test_deadlines_do_not_change_severity_or_repeat(demo):
    d = demo
    d.approve()
    d.approve('ben_thuy')
    d.request()
    d.request('cl','read',**ref(d.item()))
    d.request('bt','acknowledge',**ref(d.item('bt','ben_thuy')))
    d.now += timedelta(hours=24)
    d.request()
    first = d.item()
    assert first['escalation']==1 and first['unread']
    assert d.item('ld','ben_thuy')['unread'] and d.item('ld','ben_thuy')['level']==2
    d.now += timedelta(hours=24)
    d.request()
    assert d.item('kd')['unread'] and d.item()['level']==1 and d.item()['escalation']==2
    assert len(d.item()['history'])==3


def test_new_miss_escalates_even_if_first_acknowledged(demo):
    d = demo
    d.approve()
    d.request()
    d.request('cl','acknowledge',**ref(d.item()))
    d.now += timedelta(days=5)
    d.request()
    assert d.item()['failures']==2 and d.item('kd')['unread']
    assert d.item()['level']==3 and d.item('ld')['unread']


def test_bad_data_and_test_never_become_production_misses(demo):
    d = demo
    d.approve('all', reference='TEST-2026')
    d.approve()
    d.approve('ben_thuy')
    d.partial.add('cua_lo')
    d.fail.add('ben_thuy')
    d.request()
    assert d.item('admin','all')['kind']=='test' and len(d.calls)==2
    assert d.item()['kind']=='data' and d.item()['missing_days']==1
    bt = d.item('bt','ben_thuy')
    assert bt['kind']=='data' and bt['provisional'] and 'secret' not in str(bt)
    assert d.request('ld')['unread']==0
    d.request('bt','plan',status=422,**ref(bt),cause='Lỗi',remedy='Đối chiếu',due_date='2026-09-15',expected_tons=42)
    d.fail.clear()
    d.request('admin','check')
    assert d.item('bt','ben_thuy')['level']==2


def test_settings_and_concurrent_jobs(demo):
    d = demo
    d.approve()
    settings = dict(revision=1, warning=98, critical=97, response_hours=12)
    d.request('cl','check',status=403)
    d.request('admin','check',status=422,through='2027-01-01')
    d.request('ld','settings',status=403,**settings)
    d.request('admin','settings',status=422,**{**settings,'critical':98})
    job = monitor.reserve(d.store)
    assert job and not monitor.reserve(d.store,force=True)
    d.request('admin','settings',**settings)
    monitor.run(d.store,d,job)
    assert not ledger.snapshot(d.store,d.admin)['items']
    d.request()
    assert d.item()['level']==3 and d.item('ld')['unread']
    d.request('admin','settings',status=409,**settings)


def test_plan_revision_replaces_instead_of_resolving(demo):
    d = demo
    d.request()
    assert d.item()['kind']=='data'
    d.approve()
    d.request()
    first = d.item()
    d.approve(reference='KH-9b', marks=((10,80),))
    d.request()
    assert d.item()['kind']=='normal'
    old = next(item for item in d.request('cl')['items'] if item['id']==first['id'])
    assert old['history'][0]['action']=='replaced' and old['status']=='resolved'


def test_scoped_smarttos_pipeline_does_not_replace_user_snapshot(demo):
    from test_reporting import StubRepository, fact
    from backend.reporting import ReportingService
    d = demo
    d.approve()
    repo = StubRepository([fact(1, day=9, weight="96"),
                           fact(2, day=9, weight="200", voyage="55", production_scope="vietsun"),
                           fact(3, day=9, weight="400", terminal="ben_thuy")])
    service = ReportingService(repo=repo, max_snapshots=1)
    start = d.now.date().replace(day=1)
    end = d.now.date().replace(day=10)
    snapshot = service.get_report(start, end, 'all')
    monitor.run(d.store,service,monitor.reserve(d.store))
    item = d.item()
    assert item['actual'] == 96 and item['level']==1, item
    assert repo.calls[-1][1][:2] == (start, end + timedelta(days=1))
    assert service.get_report_snapshot(snapshot['meta']['report_id'])


@pytest.mark.parametrize('receipt,reason', [
    (dict(voyage=None, weight="30"), "cầu ban đầu"),
    (dict(weight="-25"), "khối lượng âm"),
])
def test_review_conditions_override_production_alerts_in_real_report_pipeline(demo, receipt, reason):
    from test_reporting import StubRepository, fact
    from backend.reporting import ReportingService
    d = demo
    d.approve()
    repo = StubRepository([fact(1, day=9, weight="80"), fact(2, day=9, **receipt)])
    monitor.run(d.store, ReportingService(repo=repo), monitor.reserve(d.store))
    item = d.item()
    assert item['kind']=='data' and reason in item['reason']
    assert item['level']==item['escalation']==0 and not d.item('ld')['unread']


def test_consecutive_yellow_misses_reach_business_without_promoting_severity(demo):
    d = demo
    d.approve(marks=((5,50),(10,100)))
    def split(**params):
        result = d.get_plan_report(**params)
        result['daily_history'][0]['tonnage'] = 48
        result['daily_history'][8]['tonnage'] = 48
        return result
    d.client.app.state.reporting_service = type('Source', (), {'get_plan_report': staticmethod(split)})()
    d.request()
    item = d.item('kd')
    assert item['level']==1 and item['escalation']==2 and item['unread']
    assert not d.item('ld')['unread']
    d.request('admin','check')
    assert d.item('kd') == item


def test_month_quarter_year_and_company_target_are_independent(demo):
    d = demo
    d.approve()
    d.approve('ben_thuy')
    d.approve('all', marks=((10,180),))
    d.approve(period_type='quarter', quarter='2026-Q3', month=None)
    d.approve(period_type='year', year=2026, month=None)
    d.request()
    assert d.item('admin','all')['expected']==180 and d.item('admin','all')['kind']=='normal'
    assert d.item(period='2026-Q3')['level']==1
    assert d.item(period='2026')['level']==1
    assert {c[1].month for c in d.calls}=={1,7,9}
    assert len(d.request('cl')['items'])==3


def test_new_month_final_checkpoint_and_retirement_are_distinct(demo):
    d = demo
    d.approve(marks=())
    d.amounts['cua_lo'] = 299
    d.now = d.now.replace(month=10, day=1)
    d.request()
    close = d.item()
    assert close['level']==2 and close['remaining']==1 and close['daily_required'] is None
    d.now += timedelta(days=1)
    d.request()
    assert d.item(period='2026-10')['kind']=='data' and d.item()['level']==2
    d.now += timedelta(days=7)
    d.request()
    assert d.item()['history'][0]['action']=='replaced'


def test_overdue_response_is_reopened_only_once_for_higher_audience(demo):
    d = demo
    d.approve()
    d.request()
    d.request('cl','plan',**ref(d.item()),cause='Tàu chậm', remedy='Phối hợp', due_date='2026-09-11')
    d.now += timedelta(days=1)
    d.request()
    assert d.item('kd')['unread'] and d.item()['escalation']==2
    d.request('kd','read',**ref(d.item('kd')))
    d.now += timedelta(hours=2)
    d.request()
    assert not d.item('kd')['unread'] and d.item()['escalation']==2
    assert len([e for e in d.item()['history'] if e['action']=='escalated'])==1


def test_connect_timeout_is_not_a_zero_or_a_production_event(demo, monkeypatch):
    from backend.database import DatabaseConnectTimeout
    def timeout(**kwargs):
        raise DatabaseConnectTimeout()
    d = demo
    d.approve()
    monkeypatch.setattr(d,'get_plan_report',timeout)
    d.request()
    item = d.item()
    assert item['kind']=='data' and item['actual'] is None
    assert 'Hết thời gian kết nối' in item['reason'] and not d.item('ld')['unread']
    d.now += timedelta(days=3)
    d.request()
    assert d.item()['escalation']==0 and len(d.item()['history'])==1


def test_source_outage_preserves_production_action_separate_from_data_response(demo):
    d = demo
    d.approve('ben_thuy')
    d.request()
    def current():
        return d.item('bt', 'ben_thuy')
    d.request('bt', 'plan', **ref(current()), cause='Tàu muộn', remedy='Tăng ca', expected_tons=10,
              due_date='2026-09-14')
    before = current()
    d.fail.add('ben_thuy')
    d.request('admin', 'check')
    outage = current()
    assert outage['kind']=='data' and outage['production_paused'] and outage['level']==0
    assert outage['status']=='open' and not outage['remedy_due'] and not outage['response_due']
    assert '_paused' not in outage and not d.item('kd','ben_thuy')['unread']
    d.request('bt','plan', **ref(outage), cause='Lỗi kết nối', remedy='Kiểm tra mạng', due_date='2026-09-12')
    assert current()['current_plan']['remedy']=='Kiểm tra mạng'
    d.now += timedelta(hours=2)
    d.request()
    assert current()['status']=='planned' and current()['production_paused']
    d.fail.clear()
    d.request('admin', 'check')
    recovered = current()
    assert not recovered['production_paused'] and recovered['history'][0]['action']=='resumed'
    for name in ('id','level','status','remedy_due','response_due','current_plan','escalation'):
        assert before[name]==recovered[name]
    assert recovered['current_plan']['remedy']=='Tăng ca'
    assert recovered['current_plan']['expected_tons']==10
    assert recovered['history'][1]['remedy']=='Kiểm tra mạng'
    assert recovered['remedy_due']=='2026-09-14'
    d.request('bt', 'plan', status=409, **ref(outage), cause='Cũ', remedy='Cũ', due_date='2026-09-13')
    d.request('admin', 'check')
    assert current()==recovered


@pytest.mark.parametrize('acknowledge', [False, True])
def test_unchanged_checkpoint_recovers_escalation_and_absolute_response_deadline(demo, acknowledge):
    d = demo
    d.approve('ben_thuy')
    d.request()
    def current():
        return d.item('bt', 'ben_thuy')
    if acknowledge:
        d.request('bt', 'acknowledge', **ref(current()))
    before = current()
    assert before['response_due'] is not None
    d.fail.add('ben_thuy')
    d.request('admin','check')
    d.now += timedelta(hours=6)
    d.fail.clear()
    d.request('admin','check')
    assert current()['response_due']==before['response_due']
    assert current()['status']==before['status']
    d.fail.add('ben_thuy')
    d.request('admin','check')
    d.now += timedelta(hours=19)
    d.request()
    assert current()['escalation']==0 and not d.item('ld','ben_thuy')['unread']
    d.fail.clear()
    d.request('admin','check')
    assert current()['escalation']==3 and d.item('ld','ben_thuy')['unread']


@pytest.mark.parametrize('change', ['new_marker', 'level', 'revision', 'achieved'])
def test_interrupted_response_does_not_carry_over_to_new_basis(demo, change):
    d = demo
    d.approve()
    d.request()
    d.request('cl','plan',**ref(d.item()),cause='Tàu muộn',remedy='Tăng ca',due_date='2026-09-19')
    d.partial.add('cua_lo')
    d.request('admin','check')
    interrupted = d.item()
    assert interrupted['production_paused']
    if change == 'new_marker':
        d.now += timedelta(days=5)
        # Keep the same level, but evaluate a different milestone.
        d.amounts['cua_lo'] = 144
    elif change == 'level':
        d.amounts['cua_lo'] = 80
    elif change == 'revision':
        d.approve(reference='KH-9-2')
    else:
        d.amounts['cua_lo'] = 100
    d.partial.clear()
    d.request('admin','check')
    item = d.item()
    assert not item['production_paused'] and not item['remedy_due'] and not item.get('current_plan')
    if change == 'achieved':
        assert item['status']=='resolved' and item['kind']=='normal'
    else:
        assert item['status']=='open' and item['kind']=='production' and item['unread']
        assert (item['id'] != interrupted['id']) == (change == 'revision')


def test_new_data_cause_notifies_again_without_carrying_plan_or_losing_paused_action(demo):
    d = demo
    d.approve()
    d.request()
    d.request('cl','acknowledge', **ref(d.item()))
    d.fail.add('cua_lo')
    d.request('admin','check')
    d.request('cl','plan',**ref(d.item()),cause='Mất mạng',remedy='Kiểm tra',due_date='2026-09-11')
    d.request('cl','read',**ref(d.item()))
    d.now += timedelta(days=1)
    d.request()
    reminder = d.item()
    assert reminder['kind']=='data' and reminder['unread'] and reminder['escalation']==0
    assert reminder['history'][0]['action']=='reminder'
    d.request('cl','read',**ref(reminder))
    d.request('admin','check')
    assert not d.item()['unread']
    d.fail.clear()
    d.partial.add('cua_lo')
    d.request('admin','check')
    item = d.item()
    assert item['reason']!=reminder['reason'] and item['unread'] and item['status']=='open'
    assert item['level']==item['escalation']==0 and not item['remedy_due'] and not item.get('current_plan')
    assert not d.item('kd')['unread'] and not d.item('ld')['unread']
    d.partial.clear()
    d.request('admin','check')
    assert d.item()['status']=='acknowledged' and not d.item()['response_due']
