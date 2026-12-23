"""Scope-limited alert ledger. An acknowledgement never changes measured progress."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
import json

if __package__:
    from .control_store import ControlError, TERMINALS, _iso, _json, require_admin, require_scope
else:
    from control_store import ControlError, TERMINALS, _iso, _json, require_admin, require_scope


VN = timezone(timedelta(hours=7))
ACTIVE = ('open', 'acknowledged', 'planned')


def local_day(now):
    return datetime.fromtimestamp(now, VN).date()


def settings(db):
    return db.execute('SELECT * FROM alert_settings WHERE id=1').fetchone()


def configure(actor):
    require_admin(actor)
    require_scope(actor, 'all')


def _conflict():
    raise ControlError(409, 'ALERT_CHANGED', 'Cảnh báo hoặc thiết lập đã thay đổi. Tải lại để kiểm tra.')


def event(db, alert_id, now, action, message, actor=None, **extra):
    db.execute("""INSERT INTO alert_events(alert_id,at,action,actor,by_name,details)
                  VALUES(?,?,?,?,?,?)""",
               (alert_id, now, action, actor and actor['id'], actor and actor['display_name'],
                _json(dict(message=message, **extra))))


def _can_reply(actor, terminal):
    # Membership in an escalation audience does not grant write access.
    return (actor['role'] == 'admin'
            or (actor['alert_role'] == 'operations' and terminal != 'all')
            or (actor['alert_role'] == 'business' and terminal == 'all'))


def _recipient(actor, row):
    if actor['role'] == 'admin':
        return True
    role = actor['alert_role']
    if role == 'operations':
        return row['terminal'] != 'all'
    if role == 'business':
        return row['terminal'] == 'all' or row['escalation'] >= 2
    return role == 'leadership' and row['escalation'] >= 3


def _advance(db, row, now, hours):
    """Raise the response audience at most once per milestone or deadline."""
    if row['status'] not in ACTIVE:
        return
    value = json.loads(row['assessment'])
    if value['kind'] == 'data':
        # Data checks have a responsible unit but no production severity.
        # Remind that unit once when its own corrective action is overdue.
        if row['remedy_due'] and row['remedy_due'] < local_day(now).isoformat() and not row['escalation_reason']:
            message = 'Đã qua hạn kiểm tra dữ liệu. Đề nghị đơn vị cập nhật phương án.'
            db.execute("""UPDATE plan_alerts SET escalation_reason=?,version=version+1,
                          notice=notice+1 WHERE id=?""", (message, row['id']))
            event(db, row['id'], now, 'reminder', message, level=0, escalation=0)
        return
    if value['kind'] != 'production':
        return
    rank = row['escalation']
    reason = None
    due = row['response_due']
    if value['failures'] >= 2 and rank == 1:
        rank, reason = 2, 'Chậm từ hai mốc liên tiếp. Báo phòng Kinh doanh.'
        due = None if row['status'] == 'planned' else now + hours * 3600
    if due is not None and now >= due:
        if rank == 1:
            recipient = 'Phòng Kinh doanh' if row['terminal'] == 'all' else 'đơn vị khai thác'
            reason = f'Đã đến hạn phản hồi. Nhắc lại {recipient}.'
            due += hours * 3600
            if now >= due or row['escalation_reason']:
                rank, reason = 2, 'Đơn vị chưa phản hồi sau lần nhắc. Báo phòng Kinh doanh.'
                due = now + hours * 3600
        elif rank == 2:
            rank, reason = 3, 'Quá hạn lập phương án. Báo Ban lãnh đạo.'
            due = None
        else:
            reason, due = 'Chưa có phương án khi hết hạn phản hồi.', None
    if row['remedy_due'] and row['remedy_due'] < local_day(now).isoformat():
        overdue = 'Đã qua hạn khắc phục. Cần kiểm tra lại phương án.'
        if row['escalation_reason'] != overdue:
            rank, reason, due = min(3, rank + 1), overdue, None
    if reason:
        db.execute("""UPDATE plan_alerts SET escalation=?,escalation_reason=?,response_due=?,
                      version=version+1,notice=notice+1 WHERE id=?""", (rank, reason, due, row['id']))
        event(db, row['id'], now, 'escalated', reason, level=value['level'], escalation=rank)


def advance_all(db, now, hours):
    for row in db.execute("""SELECT * FROM plan_alerts WHERE current=1
                             AND status IN ('open','acknowledged','planned')""").fetchall():
        _advance(db, row, now, hours)


def retire(db, row, now, message):
    # Superseding a plan is distinct from meeting it.
    db.execute("""UPDATE plan_alerts SET current=0,status='resolved',response_due=NULL,
                  version=version+1 WHERE id=?""", (row['id'],))
    event(db, row['id'], now, 'replaced', message)


def _pause(row, assessment):
    """Persist only the handling state while a source issue masks this checkpoint."""
    return {**{k: assessment[k] for k in ('level', 'milestone_date', 'expected')},
            **{k: row[k] for k in ('status', 'opened', 'escalation', 'escalation_reason',
                                   'response_due', 'remedy_due')}}


def record(db, key, plan_ids, as_of, value, now, hours):
    row = db.execute("""SELECT * FROM plan_alerts WHERE terminal=? AND period_type=?
                        AND period_key=? AND current=1""", key).fetchone()
    identity = _json(plan_ids)
    if row and row['plan_ids'] != identity:
        retire(db, row, now, 'Căn cứ kế hoạch đã thay đổi. Đánh giá riêng theo phiên bản mới.')
        row = None
    if row and row['as_of'] > as_of:
        return
    old = json.loads(row['assessment']) if row else {}
    previous = row['status'] if row else 'idle'
    active = value['kind'] in ('data', 'production')
    # The row already identifies plan version(s), period and terminal. Keep
    # the response across repeated data failures, even if their cause changes.
    paused = old.get('_paused')
    if value['kind'] == 'data':
        if previous in ACTIVE and old.get('kind') == 'production':
            paused = _pause(row, old)
        if paused:
            value = {**value, '_paused': paused}
    level = value['level']
    changed_kind = value['kind'] != old.get('kind')
    changed_level = level != old.get('level')
    changed_reason = value['reason'] != old.get('reason')
    new_marker = value['milestone_date'] != old.get('milestone_date')
    notify = 0
    status, rank, opened, reason, due, remedy = previous, 0, None, None, None, None
    action = None
    if active:
        if (value['kind'] == 'production' and paused
                and all(paused[k] == value[k] for k in ('level', 'milestone_date', 'expected'))):
            # Deadlines are absolute. Only a verified reading can resume the
            # original action and trigger any reminder already due.
            status, rank = paused['status'], paused['escalation']
            opened, reason = paused['opened'], paused['escalation_reason']
            due, remedy = paused['response_due'], paused['remedy_due']
            action, notify = 'resumed', 1
        elif previous not in ACTIVE or changed_kind or (value['kind'] == 'data' and changed_reason):
            status, rank, opened = 'open', level, now
            due = now + hours * 3600 if level else None
            action, notify = ('opened' if previous not in ACTIVE else 'change'), 1
        else:
            opened, remedy = row['opened'], row['remedy_due']
            rank, reason, due = row['escalation'], row['escalation_reason'], row['response_due']
            if level > old['level']:
                rank, reason = max(level, rank), None
                status, remedy, due = 'open', None, now + hours * 3600
                notify = 1
            if changed_level or new_marker or changed_reason:
                action = 'change'
    elif previous in ACTIVE:
        status = 'resolved'
        action = 'resolved' if value['kind'] == 'normal' else 'replaced'
    if not row:
        alert_id = db.execute("""INSERT INTO plan_alerts(
            terminal,period_type,period_key,plan_ids,as_of,assessment,status,opened,escalation,response_due,notice)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (*key, identity, as_of, _json(value), status,
                                                opened, rank, due, notify)).lastrowid
    else:
        if old == value and row['as_of'] == as_of:
            return
        alert_id = row['id']
        db.execute("""UPDATE plan_alerts SET as_of=?,assessment=?,status=?,opened=?,escalation=?,
                      escalation_reason=?,response_due=?,remedy_due=?,notice=notice+?,version=version+1
                      WHERE id=?""", (as_of, _json(value), status, opened, rank, reason, due, remedy, notify, alert_id))
    if action:
        message = value['reason']
        if level:
            pct = Decimal(str(value['percent'])).quantize(Decimal('0.01'), rounding=ROUND_DOWN)
            message = f"Cấp {level} · Mốc {value['milestone_date']} · {pct}% · {message}"
        if action == 'resumed':
            message = 'Tiếp tục theo dõi cảnh báo trước khi gián đoạn. ' + message
        elif value['kind'] == 'data' and paused and changed_kind:
            message += ' Tạm dừng đánh giá tiến độ, giữ lại phản hồi trước đó.'
        event(db, alert_id, now, action, message, level=level, escalation=rank, as_of=as_of,
              expected=value['expected'], actual=value['actual'], gap=value['gap'])


def change_settings(store, user, payload):
    with store._db(write=True) as db:
        actor = store._actor(db, user)
        configure(actor)
        state = settings(db)
        if state['revision'] != payload.revision:
            _conflict()
        db.execute("""UPDATE alert_settings SET warning=?,critical=?,response_hours=?,
                      revision=revision+1,signature=NULL WHERE id=1""",
                   (payload.warning, payload.critical, payload.response_hours))
        event(db, None, store.clock(), 'settings', 'Cập nhật ngưỡng và hạn phản hồi cho cảnh báo mới.',
              actor, **payload.model_dump())


def respond(store, user, action, payload):
    with store._db(write=True) as db:
        actor = store._actor(db, user)
        row = db.execute('SELECT * FROM plan_alerts WHERE id=?', (payload.id,)).fetchone()
        if not row or not (set(actor['terminals']) >= (TERMINALS if row['terminal']=='all' else {row['terminal']})):
            raise ControlError(404, 'ALERT_MISSING', 'Không tìm thấy cảnh báo trong phạm vi được cấp.')
        if row['version'] != payload.version:
            _conflict()
        if action == 'read':
            db.execute("""INSERT INTO alert_reads(alert_id,user_id,notice) VALUES(?,?,?)
                          ON CONFLICT(alert_id,user_id) DO UPDATE SET notice=excluded.notice""",
                       (row['id'], actor['id'], row['notice']))
            return
        if not _can_reply(actor, row['terminal']):
            raise ControlError(403, 'ALERT_FORBIDDEN', 'Bạn chưa được giao quyền phản hồi cảnh báo này.')
        if not row['current'] or row['status'] not in ACTIVE:
            _conflict()
        now = store.clock()
        if action == 'acknowledge':
            if row['status'] != 'open':
                _conflict()
            db.execute("""UPDATE plan_alerts SET status='acknowledged',version=version+1,
                          response_due=CASE WHEN escalation>=2 THEN response_due END WHERE id=?""", (row['id'],))
            event(db, row['id'], now, action, 'Đã tiếp nhận cảnh báo.', actor)
        elif action == 'plan':
            if payload.due_date < local_day(now):
                raise ControlError(422, 'ALERT_DATE', 'Hạn khắc phục không được trước ngày hôm nay.')
            kind = json.loads(row['assessment'])['kind']
            if payload.expected_tons is not None and kind != 'production':
                raise ControlError(422, 'ALERT_TYPE', 'Chỉ nhập sản lượng bù cho cảnh báo sản xuất.')
            db.execute("""UPDATE plan_alerts SET status='planned',version=version+1,response_due=NULL,
                          remedy_due=?,escalation_reason=NULL WHERE id=?""", (payload.due_date.isoformat(), row['id']))
            message = ('Cập nhật phương án khắc phục tiến độ.' if kind == 'production'
                       else 'Cập nhật phương án kiểm tra dữ liệu.')
            event(db, row['id'], now, action, message, actor, kind=kind,
                  cause=payload.cause, remedy=payload.remedy, due_date=payload.due_date,
                  expected_tons=float(payload.expected_tons) if payload.expected_tons is not None else None)
        else:
            raise ValueError('Unexpected action')


def _current_plan(db, alert_id, kind):
    # The data check may have received a separate action during an outage.
    # Resolve the matching one even if it fell outside the 50-event history.
    for row in db.execute("""SELECT details FROM alert_events WHERE alert_id=? AND action='plan'
                             ORDER BY id DESC""", (alert_id,)):
        details = json.loads(row['details'])
        if details.get('kind', kind) == kind:  # Pre-upgrade actions have no kind.
            return details
    return None


def snapshot(store, user):
    with store._db() as db:
        db.execute('BEGIN')
        actor = store._actor(db, user)
        clause, params = store._scope_filter(actor, None)
        cfg = settings(db)
        items = []
        rows = db.execute(f"""SELECT a.*,COALESCE(r.notice,0) AS seen FROM plan_alerts a
            LEFT JOIN alert_reads r ON r.alert_id=a.id AND r.user_id=? WHERE {clause}
            AND (a.current=1 OR a.notice>0)
            ORDER BY a.current DESC,a.as_of DESC,a.id DESC LIMIT 100""", (actor['id'], *params)).fetchall()
        for row in rows:
            active = row['current'] and row['status'] in ACTIVE
            item = json.loads(row['assessment'])
            paused = item.pop('_paused', None)
            item['production_paused'] = bool(paused and active)
            item['remedy_due'] = row['remedy_due'] if active else None
            if active and row['status'] == 'planned':
                item['current_plan'] = _current_plan(db, row['id'], item['kind'])
            history = [dict(action=e['action'], at=_iso(e['at']), by=e['by_name'], **json.loads(e['details']))
                       for e in db.execute("""SELECT * FROM alert_events WHERE alert_id=?
                                              ORDER BY id DESC LIMIT 50""", (row['id'],))]
            item.update({key: row[key] for key in ('id', 'version', 'terminal', 'period_type', 'period_key',
                                                   'as_of', 'status', 'escalation', 'escalation_reason')})
            item.update(history=history, response_due=_iso(row['response_due']) if row['response_due'] else None,
                        unread=bool(active and row['seen'] < row['notice'] and _recipient(actor, row)),
                        can_respond=bool(active and _can_reply(actor, row['terminal'])))
            items.append(item)
        # Keep SQL order (current version first) outside the active inbox.
        items.sort(key=lambda i: (0, -i['level'], not i['unread']) if i['status'] in ACTIVE else (1,))
        return dict(items=items, unread=sum(i['unread'] for i in items),
                    can_configure=actor['role']=='admin' and set(actor['terminals']) >= TERMINALS,
                    settings={k:cfg[k] for k in ('revision','warning','critical','response_hours')},
                    checked_at=_iso(cfg['checked_at']) if cfg['checked_at'] else None, as_of=cfg['as_of'],
                    checking=bool(cfg['lease'] and cfg['lease_until'] > store.clock()), failed=bool(cfg['failed']))
