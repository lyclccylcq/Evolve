"""复评任务的持久化和快照。沿用业务写事务，不启动工作线程，不调用模型。

资料、器材和训练更新必须和任务一起提交。重放缓存和新复评使用同一个报告版本检查。
"""
import hashlib
import json
import time

from . import clock, db, profile_store, session_reader, training_review as facts, weight_followup, workout
from .coach_feedback import ai_opinion, short_feedback

POLICY_KEY = 'coach_review_policy'


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()


def policy(conn=None):
    if conn is None:
        with db.connect() as opened:
            return policy(opened)
    row = conn.execute('SELECT value FROM app_setting WHERE key = ?', (POLICY_KEY,)).fetchone()
    saved = json.loads(row['value']) if row else {}
    return {'enabled': saved.get('enabled', True) is True,
            'auto_apply': saved.get('auto_apply', False) is True}


def _session(row, exercises):
    """复评只使用原有快照字段，数据库内部 ID、处方来源和报告正文不进入动作详情。"""
    result = {k: row[k] for k in ('id', 'date', 'title', 'status', 'notes', 'finished_at', 'stretch_minutes')}
    result['revision'] = facts.session_revision(row, exercises)
    result['exercises'] = []
    for ex, sets in exercises:
        item = {k: ex[k] for k in ('name', 'kind', 'target_sets', 'target_reps', 'target_weight', 'notes')}
        item['sets'] = [{k: s[k] for k in ('weight', 'reps', 'rpe', 'created_at')} for s in sets]
        result['exercises'].append(item)
    result['minutes'] = workout.session_minutes(result)
    return result


def capture(conn, source_id=0, feedback=None):
    row = conn.execute('SELECT * FROM program WHERE active=1 ORDER BY id DESC LIMIT 1').fetchone()
    program, fixed_week = None, False
    if row:
        program = facts.weekly_view({**dict(row), 'days': json.loads(row['days'])})
        fixed_week = not program.get('legacy_cycle')
        program = {k: program[k] for k in ('id', 'name', 'description', 'days')}
    rows = conn.execute("SELECT * FROM session WHERE status='done' ORDER BY date DESC,id DESC LIMIT 12").fetchall()
    ids = [r['id'] for r in rows]
    older = None
    if source_id and source_id not in ids:
        older = conn.execute("SELECT * FROM session WHERE id=? AND status='done'", (source_id,)).fetchone()
        if not older:
            raise db.NotFound('训练尚未完成或已删除')
        ids.append(source_id)
    details = session_reader.exercise_rows(conn, ids)
    recent = [_session(row, details[row['id']]) for row in rows]
    session = (_session(older, details[source_id]) if older else
               next((s for s in recent if s['id'] == source_id), None))
    if feedback is None:
        old = conn.execute("SELECT snapshot FROM coach_job WHERE kind='report' AND source_id=? ORDER BY id DESC LIMIT 1", (source_id,)).fetchone() if source_id else None
        if old:
            feedback = json.loads(old['snapshot'])['feedback']
        elif source_id:
            feedback = [dict(r) for r in conn.execute(
                "SELECT role,content,day FROM chat_message WHERE thread=? OR (thread='coach' AND day IN (?,?)) ORDER BY id DESC LIMIT 60",
                (f'session-{source_id}', session['date'], clock.today().isoformat()))][::-1]
        else:
            feedback = []
    profile = profile_store.get_profile(conn)
    gear = profile_store.current_equipment(conn, profile)
    state = {'program': program, 'profile': profile,
            'body_weight': [dict(r) for r in conn.execute('SELECT date,weight FROM body_weight ORDER BY date DESC LIMIT 14')],
            'equipment': gear or [], 'equipment_known': gear is not None,
            'last_equipment_edit': profile_store.equipment_change(conn),
            'strength': [dict(r) for r in conn.execute('SELECT exercise,weight,reps,source,date FROM strength ORDER BY exercise')],
            'recent': recent, 'session': session, 'feedback': feedback,
            'next_targets': [dict(r) for r in conn.execute("SELECT exercise,template_sig,weight,previous_weight,sources FROM next_target WHERE status='active' ORDER BY id")],
            'policy': policy(conn)}
    # 报告只看这次训练。单独复核计划时也能从最近的记录找回先前遗漏的重量偏差。
    if fixed_week and (not source_id or (recent and source_id == recent[0]['id'])):
        evidence = [(s['date'], details[s['id']]) for s in ([session] if source_id else recent)]
        gaps = facts.weight_gaps(program, evidence, state['next_targets'])
        if gaps:
            state['weight_gaps'] = gaps
    # 手动和后台复评若依据同一次训练，也应看到相同的跟进结论。
    if fixed_week and recent:
        checks = weight_followup.for_session(conn, session or recent[0])
        if checks:
            state['weight_followups'] = checks
    return state


def _event(snapshot):
    # Applying a template/next-target change is not new user evidence. This key also
    # prevents a report, a change trigger and a weekly tick compounding the same facts.
    return digest({**{k: snapshot[k] for k in ('profile', 'equipment', 'strength', 'body_weight')},
                   'recent': [{'id': s['id'], 'revision': s['revision'], 'notes': s['notes']} for s in snapshot['recent']]})


def enqueue(conn, kind, source_id, trigger, manual=False, force=False, feedback=None):
    snapshot = capture(conn, source_id, feedback)
    if kind == 'plan' and (not snapshot['program'] or (not snapshot['policy']['enabled'] and not manual)):
        return None
    key, event = digest(snapshot), _event(snapshot)
    old = conn.execute('SELECT * FROM coach_job WHERE kind=? AND source_id=? AND input_hash=? AND event_key=?',
                       (kind, source_id, key, event)).fetchone()
    conn.execute("UPDATE coach_job SET status='superseded',error='已合并到当前数据的复评' WHERE kind=? AND source_id=? AND status='queued' AND id!=?",
                 (kind, source_id, old['id'] if old else -1))
    if old:
        conn.execute('UPDATE coach_job SET updated_at=? WHERE id=?', (time.time(), old['id']))
        if old['status'] == 'superseded' or (force and old['status'] in ('ready', 'failed')) or (trigger == 'weekly' and old['status'] == 'failed'):
            conn.execute("UPDATE coach_job SET status='queued',attempts=0,available_at=?,lease_until=0,claim_token='',manual=?,trigger=?,created_at=?,error='',result='{}' WHERE id=?",
                         (time.time(), int(manual), trigger, clock.stamp(), old['id']))
        else:
            if manual and old['status'] == 'queued':
                conn.execute('UPDATE coach_job SET manual=1,available_at=? WHERE id=?', (time.time(), old['id']))
            if kind == 'report':
                report_status = 'failed' if old['status'] == 'failed' else 'pending'
                conn.execute("INSERT INTO session_report(session_id,status,revision,coach_job_id) VALUES (?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET status=excluded.status,revision=excluded.revision,coach_job_id=excluded.coach_job_id",
                             (source_id, report_status, snapshot['session']['revision'], old['id']))
            if kind == 'report' and old['status'] == 'ready':
                cached = json.loads(old['result'])
                receipt = conn.execute('SELECT * FROM coach_plan_version WHERE event_key=?', (event,)).fetchone()
                if cached.get('decision') == 'adjusted' and (not receipt or receipt['status'] != 'applied' or not same_plan(snapshot['program'], json.loads(receipt['after_plan']))):
                    cached.update(decision='kept', reason='此前调整已处理，保持你现在设置的计划，不重复采用。')
                    conn.execute('UPDATE coach_job SET result=? WHERE id=?', (dumps(cached), old['id']))
                write_report(conn, old, cached)
            return old['id']
        job_id = old['id']
    else:
        job_id = conn.execute('INSERT INTO coach_job(kind,source_id,event_key,input_hash,snapshot,available_at,manual,trigger,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                              (kind, source_id, event, key, dumps(snapshot), time.time() + (0 if manual else 2), int(manual), trigger, clock.stamp(), time.time())).lastrowid
    if kind == 'report':
        conn.execute("INSERT INTO session_report(session_id,status,revision,coach_job_id) VALUES (?,'pending',?,?) ON CONFLICT(session_id) DO UPDATE SET status='pending',revision=excluded.revision,coach_job_id=excluded.coach_job_id",
                     (source_id, snapshot['session']['revision'], job_id))
    return job_id


def queue_plan(conn, trigger, manual=False):
    return enqueue(conn, 'plan', 0, trigger, manual=manual)


def queue_report(conn, session_id, trigger='training', manual=False, force=False):
    row = conn.execute('SELECT status FROM session WHERE id=?', (session_id,)).fetchone()
    if not row or row['status'] != 'done':
        return None
    weight_followup.observe(conn, session_id)
    return enqueue(conn, 'report', session_id, trigger, manual=manual, force=force)


def enqueue_report(session_id, **kwargs):
    with db.connect() as conn:
        db.write_lock(conn)
        return queue_report(conn, session_id, **kwargs)


def after_delete(conn, session_id):
    """Remove snapshots containing an explicitly deleted session, before requeueing."""
    reports = {}
    for row in conn.execute('SELECT * FROM coach_job ORDER BY id DESC').fetchall():
        snapshot = json.loads(row['snapshot'])
        if row['source_id'] != session_id and not any(s['id'] == session_id for s in snapshot['recent']):
            continue
        if row['kind'] == 'report' and row['source_id'] != session_id:
            reports.setdefault(row['source_id'], snapshot['feedback'])
        conn.execute("UPDATE session_report SET status='outdated',coach_job_id=NULL WHERE coach_job_id=?", (row['id'],))
        conn.execute('DELETE FROM coach_plan_version WHERE job_id=?', (row['id'],))
        conn.execute('DELETE FROM coach_job WHERE id=?', (row['id'],))
    for row in conn.execute("SELECT id,sources FROM next_target WHERE status='active'").fetchall():
        if any(source['session_id'] == session_id for source in json.loads(row['sources'])):
            conn.execute("UPDATE next_target SET status='revoked' WHERE id=?", (row['id'],))
    for source_id, feedback in reports.items():
        if conn.execute("SELECT id FROM session WHERE id=? AND status='done'", (source_id,)).fetchone():
            enqueue(conn, 'report', source_id, 'history_changed', feedback=feedback)
    queue_plan(conn, 'history_changed')


def same_plan(a, b):
    return bool(a and b and all(a.get(k) == b.get(k) for k in ('id', 'name', 'description', 'days')))


LABELS = {'kept': '保持当前计划', 'adjusted': '已调整下次安排', 'confirmation_required': '有调整建议，待你确认',
          'insufficient': '信息不足，暂时保持', 'discarded': '已忽略本次建议', 'undone': '已撤销本次调整'}


def weight_gap_description(gap):
    return '记录明显低于计划' if gap.get('direction') == 'down' else '有记录明显超过计划'


def reviewed_gaps(snapshot, assessment):
    allowed = {w['exercise'] for w in (assessment or {}).get('weight_reviews', []) if w['verdict'] == 'adjust'}
    return [gap for gap in snapshot.get('weight_gaps', []) if gap['exercise'] in allowed]


def _weight_feedback(gaps, decision):
    gap = next((g for g in gaps if g['working_weight'] is not None), gaps[0])
    name = gap['exercise'] if len(gap['exercise']) <= 12 else '这个动作'
    if gap['reason']:
        return f"{name}{weight_gap_description(gap)}。\n{gap['reason']}。"
    first = f"{name}计划{gap['target_weight']:g}kg，最后{gap['sets']}组最低{gap['working_weight']:g}kg。"
    pending = ('请核对重量，确认后才会下调固定计划。' if gap.get('direction') == 'down'
               else '请核对重量，确认后才会改固定计划。')
    tip = {'confirmation_required': pending,
           'adjusted': '已按你确认的重量更新固定计划。',
           'undone': '已撤销这次重量调整。',
           'discarded': '已忽略建议，固定计划保持原样。'}.get(decision, '请查看计划复核原因。')
    return first + '\n' + tip


def write_report(conn, job, result):
    if job['kind'] != 'report':
        return
    existing = conn.execute('SELECT coach_job_id,status,revision FROM session_report WHERE session_id=?', (job['source_id'],)).fetchone()
    snapshot = json.loads(job['snapshot'])
    if existing and ((existing['coach_job_id'] is not None and existing['coach_job_id'] != job['id'])
                     or (existing['status'] == 'pending' and existing['revision'] != snapshot['session']['revision'])):
        return
    adopted = []
    for target in conn.execute("SELECT exercise,weight,sources FROM next_target WHERE status='active'"):
        if any(s['session_id'] == job['source_id'] for s in json.loads(target['sources'])):
            adopted.append(f"{target['exercise']}下次 {target['weight']:g}kg")
    session = snapshot['session']
    assessment = result.get('ai_review')
    details = [ai_opinion(result, detailed=True), ''] if assessment else []
    checks = snapshot.get('weight_followups', [])
    lines = [ai_opinion(result)] if assessment else []
    facts = []
    if checks:
        comparison = weight_followup.feedback(checks)
        facts.append(comparison)
        details += ['**上次改重的记录核对**', comparison, '']
    if result.get('weight_review'):
        gaps = reviewed_gaps(snapshot, assessment) if assessment else snapshot['weight_gaps']
        facts.append(_weight_feedback(gaps, result['decision']))
    elif not checks and not assessment:
        lines.append(short_feedback(session, result, adopted, snapshot["recent"]))
    if facts:
        lines.append('\n记录核对\n' + '\n'.join(facts))
    if adopted and assessment:
        lines.append('按进阶规则，' + '，'.join(adopted) + '。')
    if result.get('followup_started') and result['decision'] == 'adjusted':
        lines.append('下次按同样安排练完，我会核对新重量的完成情况。')
    text = '\n'.join(lines)
    for ex in session['exercises']:
        if ex['kind'] in workout.TIMED_KINDS:
            actual = f"{sum(s['reps'] for s in ex['sets'])} 分钟" if ex['sets'] else '未记录'
            details.append(f"- {ex['name']}：目标 {ex['target_reps']}，实际 {actual}")
            continue
        actual = '、'.join(f"{s['weight']:g}kg×{s['reps']}" + (f" RPE{s['rpe']:g}" if s['rpe'] is not None else '') for s in ex['sets']) or '未记录'
        details.append(f"- {ex['name']}：记录了 {len(ex['sets'])} 组；目标 {ex['target_sets']}×{ex['target_reps']} @ {ex['target_weight']:g}kg；实际 {actual}")
    if session.get('stretch_minutes') and not workout.has_logged_stretch(session):
        details.append(f"- 练后拉伸 {session['stretch_minutes']} 分钟")
    details += ['\n**计划复核依据**', LABELS[result['decision']]]
    if not assessment or result['reason'] != assessment['reason']:
        details.append(result['reason'])
    details.extend(result['changes'])
    if adopted:
        details += ['\n**按既有规则采用的下次目标**', *adopted]
    conn.execute("INSERT INTO session_report(session_id,status,content,revision,details,coach_job_id,generated_date) VALUES (?,'ready',?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET status='ready',content=excluded.content,revision=excluded.revision,details=excluded.details,coach_job_id=excluded.coach_job_id,generated_date=excluded.generated_date",
                 (job['source_id'], text, session['revision'], '\n'.join(details), job['id'], clock.today().isoformat()))
