"""Evaluate official throughput plans once per cycle, independent of the user's report filters."""
from collections import defaultdict
from datetime import date, timedelta
import logging
import re
from uuid import uuid4

if __package__:
    from . import plan_alerts as ledger
    from .berth_scope import BERTH_RULE_VERSION
    from .database import DatabaseConnectTimeout
    from .control_store import TERMINALS, _json, throughput_progress_item, saved_plan_period
    from .plan_alert_eval import evaluate
else:
    import plan_alerts as ledger
    from berth_scope import BERTH_RULE_VERSION
    from database import DatabaseConnectTimeout
    from control_store import TERMINALS, _json, throughput_progress_item, saved_plan_period
    from plan_alert_eval import evaluate


log = logging.getLogger(__name__)
INTERVAL = 3600
# Recheck recently ended periods to pick up late shift entries.
CLOSE_WINDOW = 7


def _jobs(db, store, through):
    rows = db.execute("""SELECT p.* FROM plans p
        WHERE p.status='approved' AND p.metric='tonnage' AND p.period_type IN ('month','quarter','year')
        AND NOT EXISTS (SELECT 1 FROM plans n WHERE n.terminal=p.terminal AND n.period_key=p.period_key
            AND n.metric=p.metric AND n.period_type=p.period_type AND n.status='approved' AND n.version>p.version)
        ORDER BY p.id""")
    periods = defaultdict(dict)
    for row in rows:
        plan = store._plan_view(row, row['version'])
        end = date.fromisoformat(plan['period_end'])
        if (plan['period_start'] <= through.isoformat() and end >= through - timedelta(days=CLOSE_WINDOW)):
            periods[plan['period_type'], plan['period_key']][plan['terminal']] = plan
    # Monthly coverage is required for each operating site, including when the
    # only company plan in the current month is an exercise.
    month = through.strftime('%Y-%m')
    periods.setdefault(('month', month), {})
    jobs = {}
    for (kind, key), plans in periods.items():
        for terminal in (*sorted(TERMINALS), 'all'):
            if terminal == 'all' and 'all' not in plans:
                # The combined target requires two matching, approved site plans.
                selected = [plans[t] for t in sorted(TERMINALS) if t in plans and not plans[t]['is_deleted']]
            else:
                plan = plans.get(terminal)
                selected = [plan] if plan and not plan['is_deleted'] else []
            if selected or (kind == 'month' and key == month):
                jobs[terminal, kind, key] = selected
    return jobs


def _signature(jobs, through, revision):
    return _json([through, revision, [[key, [p['id'] for p in plans]] for key, plans in jobs.items()]])


def _issue(reason, kind='data'):
    return dict(kind=kind, reason=reason, level=0, expected=None, actual=None, gap=None, percent=None,
                milestone_date=None, target=None, cumulative=None, remaining=None, days_left=None,
                daily_required=None, failures=0, provisional=True, missing_days=0)


def _assess(service, key, plans, through, cfg, reports):
    terminal, kind, period_key = key
    if not plans:
        return _issue('Chưa có kế hoạch tháng đã duyệt để theo dõi sản lượng.')
    if any(re.match(r'^TEST(?:[-\s]|$)', p['reference'].strip(), re.I) for p in plans):
        return _issue('Kế hoạch thử, không phát thông báo điều hành.', 'test')
    source = 'terminal'
    if terminal == 'all':
        source = 'company' if plans[0]['terminal'] == 'all' else 'terminals'
        if source == 'terminals' and len(plans) != len(TERMINALS):
            return _issue('Chưa đủ kế hoạch đã duyệt của hai xí nghiệp cho cùng kỳ.')
    start = date.fromisoformat(plans[0]['period_start'])
    report_key = terminal, start, through
    if report_key not in reports:
        try:
            # This is the same scoped report as the dashboard. A client cannot
            # trigger a change by submitting numbers, a historic date or snapshot.
            report = service.get_plan_report(start_date=start, end_date=through, terminal=terminal,
                                             production_scope='nghe_tinh')
            meta = report['meta']
            if (meta.get('berth_rule_version') != BERTH_RULE_VERSION or not meta.get('source_read_at')
                    or meta['filters']['terminal'] != terminal):
                raise ValueError('Wrong report scope or missing timestamp')
            # Retain only daily totals for periods sharing a start date.
            reports[report_key] = {k: report[k] for k in ('meta', 'daily_history', 'overview')}
        except DatabaseConnectTimeout:
            log.warning('Plan alert source connection timed out')
            reports[report_key] = 'Hết thời gian kết nối SmartTOS. Kiểm tra kết nối trước khi đánh giá tiến độ.'
        except Exception as exc:
            log.warning('Plan alert source unavailable (%s)', type(exc).__name__)
            reports[report_key] = 'Chưa đọc được báo cáo SmartTOS đúng phạm vi. Cần kiểm tra nguồn dữ liệu.'
    report = reports[report_key]
    if isinstance(report, str):
        return _issue(report)
    overview = report['overview']
    item = throughput_progress_item(dict(plans[0], period_type=kind, period_key=period_key),
                                    plans, overview.get('total_tonnage'),
                                    overview.get('tonnage_status'), source)
    return evaluate(report, item, through=through, thresholds=(cfg['warning'], cfg['critical']))


def reserve(store, *, force=False, user=None):
    """A short SQLite transaction claims the job. Never hold it while reading SmartTOS."""
    now = store.clock()
    through = ledger.local_day(now) - timedelta(days=1)
    with store._db(write=True) as db:
        if user is not None:
            ledger.configure(store._actor(db, user))
        cfg = dict(ledger.settings(db))
        if cfg['lease'] and cfg['lease_until'] > now:
            return None
        jobs = _jobs(db, store, through)
        signature = _signature(jobs, through, cfg['revision'])
        due = (force or signature != cfg['signature'] or cfg['checked_at'] is None
               or now - cfg['checked_at'] >= INTERVAL)
        if not due or (not force and cfg['failed'] and now - cfg['last_attempt'] < 300):
            ledger.advance_all(db, now, cfg['response_hours'])
            return None
        token = uuid4().hex
        db.execute('UPDATE alert_settings SET lease=?,lease_until=?,last_attempt=? WHERE id=1',
                   (token, now + 900, now))
    return token, through, jobs, signature, cfg


def run(store, service, job):
    if not job:
        return
    token, through, jobs, signature, cfg = job
    try:
        reports, results = {}, {}
        for key, plans in jobs.items():
            period = saved_plan_period(key[1], key[2])
            end = min(date.fromisoformat(period['period_end']), through)
            value = _assess(service, key, plans, end, cfg, reports)
            results[key] = ([p['id'] for p in plans], end.isoformat(), value)
        with store._db(write=True) as db:
            state = ledger.settings(db)
            if state['lease'] != token:
                return
            now = store.clock()
            current = ledger.local_day(now) - timedelta(days=1)
            if (through != current or _signature(_jobs(db, store, current), current, state['revision']) != signature):
                db.execute('UPDATE alert_settings SET lease=NULL,lease_until=NULL,signature=NULL WHERE id=1')
                return
            for row in db.execute('SELECT * FROM plan_alerts WHERE current=1').fetchall():
                key = row['terminal'], row['period_type'], row['period_key']
                if key not in jobs:
                    ledger.retire(db, row, now, 'Kỳ đã qua thời gian theo dõi hoặc kế hoạch không còn hiệu lực.')
            for key, (ids, day, value) in results.items():
                ledger.record(db, key, ids, day, value, now, cfg['response_hours'])
            ledger.advance_all(db, now, cfg['response_hours'])
            db.execute("""UPDATE alert_settings SET lease=NULL,lease_until=NULL,checked_at=?,
                          as_of=?,signature=?,failed=0 WHERE id=1""", (now, through.isoformat(), signature))
    except Exception as exc:
        log.error('Plan alert check failed (%s)', type(exc).__name__)
        with store._db(write=True) as db:
            db.execute('UPDATE alert_settings SET lease=NULL,lease_until=NULL,failed=1 WHERE lease=?', (token,))
        raise
