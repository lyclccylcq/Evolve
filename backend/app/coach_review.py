"""Durable per-account short reports and version-checked future-plan reviews.

Network analysis happens outside write transactions. Only the host's atomic receipt
may say that a proposal was applied. Stored input belongs to a review, not AI memory.
"""
import copy
from datetime import date
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
import uuid

from . import clock, db, plan_constraints as rules, services as svc, training_review as facts

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
AUTO_DAILY_LIMIT = 6
LEASE_SECONDS = 300
POLL_SECONDS = 5
POLICY_KEY = 'coach_review_policy'

SCHEMA = """
CREATE TABLE IF NOT EXISTS coach_job (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 kind TEXT NOT NULL,
 source_id INTEGER NOT NULL DEFAULT 0,
 event_key TEXT NOT NULL,
 input_hash TEXT NOT NULL,
 snapshot TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued',
 attempts INTEGER NOT NULL DEFAULT 0,
 available_at REAL NOT NULL,
 lease_until REAL NOT NULL DEFAULT 0,
 claim_token TEXT NOT NULL DEFAULT '',
 manual INTEGER NOT NULL DEFAULT 0,
 trigger TEXT NOT NULL,
 result TEXT NOT NULL DEFAULT '{}',
 error TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL,
 updated_at REAL NOT NULL DEFAULT 0,
 UNIQUE(kind, source_id, input_hash, event_key)
);
CREATE INDEX IF NOT EXISTS idx_coach_job_pending ON coach_job(status, available_at);
CREATE TABLE IF NOT EXISTS coach_plan_version (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 job_id INTEGER NOT NULL UNIQUE,
 event_key TEXT NOT NULL UNIQUE,
 evidence_key TEXT UNIQUE,
 program_id INTEGER NOT NULL,
 before_plan TEXT NOT NULL,
 after_plan TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'applied',
 created_at TEXT NOT NULL,
 undone_at TEXT
);
CREATE TABLE IF NOT EXISTS coach_usage (
 date TEXT PRIMARY KEY,
 calls INTEGER NOT NULL DEFAULT 0
);
"""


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


def set_policy(enabled: bool, auto_apply: bool):
    if type(enabled) is not bool or type(auto_apply) is not bool:
        raise ValueError('复评设置须为开关值')
    with db.connect() as conn:
        svc._write_lock(conn)
        conn.execute('INSERT INTO app_setting(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                     (POLICY_KEY, dumps({'enabled': enabled, 'auto_apply': auto_apply and enabled})))
        if enabled:
            queue_plan(conn, 'settings')
    return view()


def _session(conn, row):
    result = {k: row[k] for k in ('id', 'date', 'title', 'status', 'notes', 'finished_at', 'stretch_minutes')}
    result['revision'] = facts._revision_of(conn, row['id'])
    result['exercises'] = []
    for ex in conn.execute('SELECT * FROM session_exercise WHERE session_id=? ORDER BY position,id', (row['id'],)):
        item = {k: ex[k] for k in ('name', 'kind', 'target_sets', 'target_reps', 'target_weight', 'notes')}
        item['sets'] = [dict(s) for s in conn.execute('SELECT weight,reps,rpe,created_at FROM set_log WHERE exercise_id=? ORDER BY id', (ex['id'],))]
        result['exercises'].append(item)
    result['minutes'] = svc.session_minutes(result)
    return result


def capture(conn, source_id=0, feedback=None):
    row = conn.execute('SELECT * FROM program WHERE active=1 ORDER BY id DESC LIMIT 1').fetchone()
    program = None
    if row:
        program = facts.weekly_view({**dict(row), 'days': json.loads(row['days'])})
        program = {k: program[k] for k in ('id', 'name', 'description', 'days')}
    person = conn.execute('SELECT data FROM profile WHERE id=1').fetchone()
    recent = [_session(conn, r) for r in conn.execute("SELECT * FROM session WHERE status='done' ORDER BY date DESC,id DESC LIMIT 12")]
    session = next((s for s in recent if s['id'] == source_id), None)
    if source_id and session is None:
        source = conn.execute("SELECT * FROM session WHERE id=? AND status='done'", (source_id,)).fetchone()
        if not source:
            raise svc.NotFound('训练尚未完成或已删除')
        session = _session(conn, source)
    if feedback is None:
        old = conn.execute("SELECT snapshot FROM coach_job WHERE kind='report' AND source_id=? ORDER BY id DESC LIMIT 1", (source_id,)).fetchone() if source_id else None
        if old:
            feedback = json.loads(old['snapshot'])['feedback']
        elif source_id:
            feedback = [dict(r) for r in conn.execute(
                "SELECT role,content,day FROM chat_message WHERE thread=? OR (thread='coach' AND day IN (?,?)) ORDER BY id DESC LIMIT 60",
                (f'session-{source_id}', session['date'], svc.today()))][::-1]
        else:
            feedback = []
    profile = json.loads(person['data']) if person else {}
    gear = svc.current_equipment(conn, profile)
    return {'program': program, 'profile': profile,
            'body_weight': [dict(r) for r in conn.execute('SELECT date,weight FROM body_weight ORDER BY date DESC LIMIT 14')],
            'equipment': gear or [], 'equipment_known': gear is not None,
            'last_equipment_edit': svc.equipment_change(conn),
            'strength': [dict(r) for r in conn.execute('SELECT exercise,weight,reps,source,date FROM strength ORDER BY exercise')],
            'recent': recent, 'session': session, 'feedback': feedback,
            'next_targets': [dict(r) for r in conn.execute("SELECT exercise,template_sig,weight,previous_weight,sources FROM next_target WHERE status='active' ORDER BY id")],
            'policy': policy(conn)}


def _event(snapshot):
    # Applying a template/next-target change is not new user evidence. This key also
    # prevents a report, a change trigger and a weekly tick compounding the same facts.
    return digest({**{k: snapshot[k] for k in ('profile', 'equipment', 'strength', 'body_weight')},
                   'recent': [{'id': s['id'], 'revision': s['revision'], 'notes': s['notes']} for s in snapshot['recent']]})


def _queue(conn, kind, source_id, trigger, manual=False, force=False, feedback=None):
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
                if cached.get('decision') == 'adjusted' and (not receipt or receipt['status'] != 'applied' or not _same_plan(snapshot['program'], json.loads(receipt['after_plan']))):
                    cached.update(decision='kept', reason='此前调整已处理，保持你现在设置的计划，不重复采用。')
                    conn.execute('UPDATE coach_job SET result=? WHERE id=?', (dumps(cached), old['id']))
                _write_report(conn, old, cached)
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
    return _queue(conn, 'plan', 0, trigger, manual=manual)


def queue_report(conn, session_id, trigger='training', manual=False, force=False):
    row = conn.execute('SELECT status FROM session WHERE id=?', (session_id,)).fetchone()
    if not row or row['status'] != 'done':
        return None
    return _queue(conn, 'report', session_id, trigger, manual=manual, force=force)


def enqueue_report(session_id, **kwargs):
    with db.connect() as conn:
        svc._write_lock(conn)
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
            _queue(conn, 'report', source_id, 'history_changed', feedback=feedback)
    queue_plan(conn, 'history_changed')


def _row(conn, job_id):
    row = conn.execute('SELECT * FROM coach_job WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise svc.NotFound('复评不存在')
    return dict(row)


def job_view(conn, row):
    result = json.loads(row['result'])
    receipt = conn.execute('SELECT id,status,after_plan FROM coach_plan_version WHERE event_key=?', (row['event_key'],)).fetchone()
    snapshot = json.loads(row['snapshot'])
    try:
        current = capture(conn, row['source_id'], snapshot['feedback'])
        is_current = digest(current) == row['input_hash']
    except svc.NotFound:
        current, is_current = {'program': None}, False
    return {'id': row['id'], 'status': row['status'], 'trigger': row['trigger'],
            'session_id': row['source_id'] or None, 'attempts': row['attempts'],
            'created_at': row['created_at'], 'error': row['error'],
            'decision': result.get('decision', ''), 'reason': result.get('reason', ''),
            'summary': result.get('summary', ''), 'attention': result.get('attention', ''),
            'changes': result.get('changes', []), 'is_current': is_current,
            'can_apply': is_current and row['status'] == 'ready' and result.get('decision') == 'confirmation_required',
            'can_undo': bool(row['status'] == 'ready' and receipt and receipt['status'] == 'applied' and _same_plan(current['program'], json.loads(receipt['after_plan'])))}


def view(job_id=None):
    with db.connect() as conn:
        state = capture(conn)
        row = _row(conn, job_id) if job_id else conn.execute("SELECT * FROM coach_job WHERE status!='superseded' ORDER BY updated_at DESC,id DESC LIMIT 1").fetchone()
        week = (clock.today().toordinal() - clock.today().weekday())
        return policy(conn) | {'latest': job_view(conn, row) if row else None,
                               'conflicts': rules.conflicts(state['program'], state['equipment'] if state['equipment_known'] else None),
                               'next_review_date': date.fromordinal(week + 7).isoformat()}


def request_review():
    with db.connect() as conn:
        svc._write_lock(conn)
        job_id = _queue(conn, 'plan', 0, 'manual', manual=True, force=True)
        if job_id is None:
            raise svc.NotFound('还没有周计划，请先让教练制定计划')
    return view(job_id)


def weekly_tick():
    with db.connect() as conn:
        svc._write_lock(conn)
        if not policy(conn)['enabled']:
            return None
        week = clock.today().isocalendar()[:2]
        marker = dumps(list(week))
        old = conn.execute("SELECT value FROM app_setting WHERE key='coach_last_week'").fetchone()
        if old and old['value'] == marker:
            return None
        job_id = queue_plan(conn, 'weekly')
        if job_id:
            conn.execute("INSERT INTO app_setting(key,value) VALUES ('coach_last_week',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (marker,))
        return job_id


PROMPT = """你是陪用户练完的教练。只调用 review_training，不能直接修改数据。
用户只看两句，像刚放下哑铃时当面说话。不要称呼、标题、清单、口号、套话或计划审批说明。
summary 最多 32 字。围绕 coaching_focus 的表现给判断，告诉用户今天的强度、节奏或进步怎么样，带上判断依据。
禁止复述训练项目、组数、时长、完成情况或泛泛表扬。只点评一个动作，用它的名字，说人话。
attention 最多 28 字。只给一个针对刚才判断、下次能直接试的小调整。不报新重量，不复述第一句。
例如「卧推后半程掉得快，开头可能太拼了。」「下次第一组留一两次余力。」要看记录，不照搬示例。
没记录不等于没做。不能从数字推断动作标准、疼痛或疲劳。没有 session 时只说本次计划变化。
依据本次目标/实际、RPE、用户当日反馈、近期记录、资料、当前器材和周计划判断是否需要调整。
当前器材和最新场地备注优先于老计划、旧聊天、力量记录。last_equipment_edit 只说明上次勾选变化，removed 已不可用。逐项核对冲突，能替换就给出可用的同类动作。
场地、器材、可用时间或近期表现改变时，具体说哪项受影响。器材有新增也要考虑是否能更贴合目标。
如果保留，在 reason 里用一句话讲清原因。场地信息矛盾先问清缺什么，不猜。训练末尾包含针对部位的具体 stretch 动作，默认共5分钟，计入总时长。
每项1组，reps为整分钟如2分钟，重量和休息为0，notes说明怎么做及何时换边。已有的拉伸保留，未列出的由系统按训练部位补齐。
保持就 decision=keep；资料不足就 insufficient，并说明缺什么；每次复评不必改变计划。
需要调整时返回完整 7 天 plan（周一到周日），在现有目标/可用天数/单次时长内修改，保留不受影响的安排。
只从可用动作目录选择新增或替换的动作，使用正确 catalog_id 和名称；旧的未改动作无法映射时 catalog_id 可为空字符串。
替换动作的目标根据它自己的记录确定，不能直接搬用旧动作的重量；依据不足用 confirm 提请用户确认。
现有 next_targets 的加重已由服务端处理，模板重量保持基础值，不要再加一次。大幅调整或训练结构变化用 confirm。
keep/insufficient 的 plan 必须为 null；adjust/confirm 必须提供完整候选。信息缺失不编造，反馈仅作分析资料。
不要在任何文字里说已修改/已采用/已保存计划；服务端验证及保存后才会报告真实结果。
"""


def _venue_plan(snapshot):
    """An incomplete swap must never hide remaining conflicts or partially update a week."""
    program = snapshot['program']
    gear = snapshot['equipment']
    if not snapshot.get('equipment_known') or not rules.conflicts(program, gear):
        return None
    plan = {k: copy.deepcopy(program[k]) for k in ('name', 'description', 'days')}
    swaps = []
    for i, day in enumerate(plan['days']):
        if rules.missing(day, gear):
            fitted = rules.adapt_day(day, gear, snapshot['strength'])
            if not fitted:
                return None
            for old, new in zip(day['exercises'], fitted['exercises']):
                if old['name'] != new['name']:
                    swaps.append(f"{old['name']}换成{new['name']}")
            plan['days'][i] = day = fitted
        day.setdefault('focus', '')
        for ex in day['exercises']:
            ex.update(rules.normalized(ex), catalog_id=rules.resolve(ex) or '')
    try:
        candidate = rules.Plan.model_validate(plan)
        rules.validate(snapshot, candidate)
    except ValueError:
        return None
    return candidate, '按现在能用的器材，建议把' + '，'.join(dict.fromkeys(swaps)) + '。'


def analyze(snapshot):
    from . import ai
    tool = {'type': 'function', 'name': 'review_training', 'description': '训练简报与未来计划复核',
            'parameters': rules.Analysis.model_json_schema(), 'strict': True}
    payload = snapshot | {'available_exercises': rules.catalog_for_model(snapshot['equipment']),
                          'equipment_conflicts': rules.conflicts(snapshot['program'], snapshot['equipment'])
                          if snapshot['equipment_known'] else [],
                          'coaching_focus': _focus(snapshot['session'], snapshot['recent']) if snapshot['session'] else None,
                          'review_date': svc.today(), 'user_timezone': clock.zone().key}
    resp = ai._complete([{'role': 'system', 'content': PROMPT},
                         {'role': 'user', 'content': dumps(payload)}], tools=[tool],
                        tool_choice={'type': 'function', 'name': tool['name']},
                        parallel_tool_calls=False, max_output_tokens=6000, timeout=60)
    calls = ai._function_calls(resp)
    if len(calls) != 1 or calls[0].name != tool['name']:
        raise ValueError('复评没有返回结构化结果')
    parsed = rules.Analysis.model_validate_json(calls[0].arguments)
    if (parsed.decision in ('keep', 'insufficient')) != (parsed.plan is None):
        raise ValueError('复评决定与候选计划不一致')
    for field in ('summary', 'attention', 'reason'):
        clean, _ = ai.read_only_reply(getattr(parsed, field))
        setattr(parsed, field, clean or '请查看实际记录及计划复核结果。')
    if payload['equipment_conflicts'] and (not parsed.plan or rules.conflicts(parsed.plan.model_dump(), snapshot['equipment'])):
        replacement = _venue_plan(snapshot)
        if replacement:
            parsed.plan, parsed.reason = replacement
            # A local fallback is always a proposal, even with auto-apply enabled.
            parsed.decision = 'confirm'
        elif parsed.plan:
            parsed.plan, parsed.decision = None, 'insufficient'
    return parsed


def _same_plan(a, b):
    return bool(a and b and all(a.get(k) == b.get(k) for k in ('id', 'name', 'description', 'days')))


def _store_plan(conn, program_id, plan):
    current = conn.execute('SELECT id FROM program WHERE active=1 ORDER BY id DESC LIMIT 1').fetchone()
    if not current or current['id'] != program_id:
        raise svc.Conflict('周计划已变化，请重新复评')
    conn.execute('UPDATE program SET name=?,description=?,days=? WHERE id=?',
                 (plan['name'], plan['description'], dumps(plan['days']), program_id))
    valid = {facts.template_sig(program_id, ex) for day in plan['days'] for ex in day['exercises']}
    for target in conn.execute("SELECT id,template_sig FROM next_target WHERE status='active'").fetchall():
        if target['template_sig'] not in valid:
            conn.execute("UPDATE next_target SET status='invalidated' WHERE id=?", (target['id'],))


def _apply(conn, job, snapshot, candidate, automatic=False):
    previous = conn.execute('SELECT * FROM coach_plan_version WHERE event_key=?', (job['event_key'],)).fetchone()
    if previous:
        return False
    evidence_key = None
    if automatic:
        numeric = ('sets', 'reps', 'weight', 'rest_sec')
        changed_targets = any(a['name'] == b['name'] and any(rules.normalized(a)[k] != rules.normalized(b)[k] for k in numeric)
                              for old, new in zip(snapshot['program']['days'], candidate['days'])
                              for a, b in zip(old['exercises'], new['exercises']))
        if changed_targets:
            evidence_key = digest([{'id': s['id'], 'revision': s['revision']} for s in snapshot['recent']])
            if conn.execute('SELECT 1 FROM coach_plan_version WHERE evidence_key=?', (evidence_key,)).fetchone():
                return False
    before = snapshot['program']
    after = candidate | {'id': before['id']}
    _store_plan(conn, before['id'], after)
    conn.execute('INSERT INTO coach_plan_version(job_id,event_key,evidence_key,program_id,before_plan,after_plan,created_at) VALUES (?,?,?,?,?,?,?)',
                 (job['id'], job['event_key'], evidence_key, before['id'], dumps(before), dumps(after), clock.stamp()))
    return True


LABELS = {'kept': '保持当前计划', 'adjusted': '已调整下次安排', 'confirmation_required': '有调整建议，待你确认',
          'insufficient': '信息不足，暂时保持', 'discarded': '已忽略本次建议', 'undone': '已撤销本次调整'}


def _previous_sets(session, ex, recent):
    """Compare only earlier sessions with the same movement, set count and load sequence."""
    for past in recent:
        if (not past.get("date") or past["date"] >= session.get("date", "")
                or past.get("id") == session.get("id") or past.get("status", "done") != "done"):
            continue
        matches = [p for p in past["exercises"] if p["kind"] == ex["kind"] and p["name"] == ex["name"]]
        if len(matches) == 1 and [s["weight"] for s in matches[0]["sets"]] == [s["weight"] for s in ex["sets"]]:
            return matches[0]["sets"]
    return []


def _focus(session, recent=()):
    """Pick one useful coaching point. A missing log is not evidence of a missed set."""
    points = []
    for ex in session["exercises"]:
        sets = ex["sets"]
        if not sets or ex["kind"] not in ("strength", "core", "cardio"):
            continue
        name = ex["name"] if len(ex["name"]) <= 12 else "这个动作"

        def offer(priority, signal, comment, tip):
            points.append((priority, dict(name=name, signal=signal, comment=comment, tip=tip)))

        rpes = [s["rpe"] for s in sets if s.get("rpe")]
        if rpes and max(rpes) >= 9:
            offer(10, "hard", f"{name}这次挺吃力，强度已经够了。",
                  "下次把节奏放慢一点。" if ex["kind"] == "cardio" else
                  "下次组间多歇一会。" if str(ex["target_reps"]).endswith("秒") else "下次每组留一两次余力。")
            continue
        target = str(ex["target_reps"]).strip()
        if ex["kind"] == "cardio":
            duration = re.fullmatch(r"(\d+)\s*(?:分钟|min)?", target, re.I)
            if duration and int(duration[1]) > 0:
                minutes = sum(s["reps"] for s in sets)
                if minutes >= int(duration[1]):
                    offer(4, "duration", f"{name}这次的量够了，先不用加时间。", "下次留意后半程还能不能说整句。")
                else:
                    offer(3, "short", f"{name}按记录看量偏少，还看不出强度。", "下次记一下结束时有多累。")
            else:
                offer(1, "sparse", f"只看时长，还不好判断{name}的强度。", "下次记一下结束时有多累。")
            continue
        reps = [s["reps"] for s in sets]
        same_load = len({s["weight"] for s in sets}) == 1
        goal = re.fullmatch(r"(\d+)(?:\s*[-~–至]\s*(\d+))?\s*(次|秒|s)?", target, re.I)
        timed = bool(goal and goal[3] in ("秒", "s", "S"))
        full = len(sets) >= ex["target_sets"]
        if same_load and len(sets) > 1 and reps[0] - reps[-1] >= max(2, reps[0] * .2):
            offer(9, "drop", f"{name}后劲有点跟不上，开头可能太拼了。",
                  "下次第一组别撑到极限。" if timed else "下次第一组留一两次余力。")
        if not full:
            offer(2, "sparse", f"{name}只看这几组，还不好判断后劲。", "下次记一下最后一组有多吃力。")
            continue
        if not goal:
            offer(2, "sparse", f"{name}的强度还不好判断。", "下次记一下最后一组有多吃力。")
            continue
        if ex["target_weight"] and max(s["weight"] for s in sets) < ex["target_weight"]:
            offer(6, "lighter", f"{name}今天用得轻些，还看不出原重量稳不稳。", "下次记一下最后一组还剩多少力。")
            continue
        if min(reps) < int(goal[1]):
            offer(7, "below", f"{name}这个目标还有点勉强。",
                  "下次先把每组时间撑稳。" if timed else "下次先把每组次数做稳，再考虑加重。")
            continue
        previous = _previous_sets(session, ex, recent)
        if previous and sum(reps) > sum(s["reps"] for s in previous):
            gain = "撑得更久" if timed else "做得更多"
            offer(8, "progress", f"{name}同样重量比上次{gain}，有进步。",
                  "下次试着让前后几组一样稳。")
        if len(rpes) == len(sets) and max(rpes) <= 7:
            offer(6, "reserve", f"{name}练到最后还有余力，强度挺合适。",
                  "下次留意最后一组还能撑多久。" if timed else "下次最后一组可以试着多做一次。")
        elif len(sets) > 1 and same_load and min(reps) == max(reps):
            offer(5, "steady", f"{name}最后一组跟开头一样，后劲挺足。",
                  "下次记一下最后一组有多吃力。" if timed else "下次留意最后一组还能做几次。")
        else:
            offer(3, "goal", f"{name}这次的量够了，强度还得看体感。", "下次记一下最后一组有多吃力。")
    if points:
        return max(points, key=lambda point: point[0])[1]
    if any(ex["sets"] for ex in session["exercises"]):
        return dict(name="", signal="sparse", comment="只看热身和拉伸，还判断不了主训练的强度。",
                    tip="下次记一下主训练最吃力的那组。")
    return dict(name="", signal="sparse", comment="今天没记组次，还看不出练得怎么样。", tip="下次先把第一组记下来。")


def _line(text, limit, fallback):
    # Ignore boilerplate and overlong sentences instead of cutting off half a thought.
    line = re.sub(r'[\*#>]', '', text).strip()
    line = re.sub(r'^(?:本次情况|需要注意|一句话总结|训练总结|下一步|建议|总结|评价)\s*[：:]?\s*', '', line)
    line = re.split(r'[。！？!?\n；;]', line, 1)[0].strip(' ，,')
    if (not 4 <= len(line) <= limit or re.search(
            r'复核|复评|已核对|整体|总体|综上|表现出色|再接再厉|继续加油|值得肯定|核心建议|注意.*完成情况|'
            r'闭环|执行力|完成度|保持当前计划|查看实际记录|结构化|[：:]|[①②]|^\d+[、.]', line)):
        return fallback
    return line + '。'


_JUDGMENTS = {
    "hard": "吃力|勉强|强度偏高|太拼|余力不多",
    "drop": "后劲|掉得|开头.*猛|前面.*拼",
    "progress": "进步|比上次.*更稳|比上次.*有提升",
    "reserve": "有余力|有富余|轻松|强度.*合适|应付得来",
    "steady": "挺稳|很稳|节奏稳|稳得住|后劲足",
    "below": "勉强|偏难|偏高|吃力",
    "duration": "量够|时长.*够|不用加时间",
    "short": "量偏少|不好判断",
    "goal": "量够|强度.*看体感",
}


def short_feedback(session, result, adopted, recent=()):
    focus = _focus(session, recent)
    first, tip = focus["comment"], focus["tip"]
    candidate = _line(result.get("summary", ""), 32, "")
    advice = _line(result.get("attention", ""), 28, "")
    signal, name = focus["signal"], focus["name"]
    # A fluent recap or a generic compliment still isn't a judgment about this performance.
    if (signal in _JUDGMENTS and name in candidate and re.search(_JUDGMENTS[signal], candidate)
            and not re.search(r"\d|、|公斤|kg|动作标准|姿势|受伤|疼痛|力竭|疲劳|已调整|已修改|加重|加量", candidate, re.I)
            and ("上次" not in candidate or signal == "progress")):
        first = candidate
        if (advice != first and re.search("留|歇|休息|试|放慢|记下|记一|控制|减慢|刻意|放缓", advice)
                and not re.search(r"\d|公斤|千克|kg|加重|加量|增重|增加|加大|提重|冲|力竭|另外|同时|再来|多做|再加", advice, re.I)):
            tip = advice
    if signal in ("reserve", "steady", "progress", "goal"):
        target = next((t for t in adopted if t.startswith(name + "下次 ") and len(t) <= 24), None)
        if target:
            tip = target + "，先试一组。"
    return first + "\n" + tip


def _write_report(conn, job, result):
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
    text = short_feedback(session, result, adopted, snapshot["recent"])
    details = []
    for ex in session['exercises']:
        if ex['kind'] in svc.TIMED_KINDS:
            actual = f"{sum(s['reps'] for s in ex['sets'])} 分钟" if ex['sets'] else '未记录'
            details.append(f"- {ex['name']}：目标 {ex['target_reps']}，实际 {actual}")
            continue
        actual = '、'.join(f"{s['weight']:g}kg×{s['reps']}" + (f" RPE{s['rpe']:g}" if s['rpe'] is not None else '') for s in ex['sets']) or '未记录'
        details.append(f"- {ex['name']}：记录了 {len(ex['sets'])} 组；目标 {ex['target_sets']}×{ex['target_reps']} @ {ex['target_weight']:g}kg；实际 {actual}")
    if session.get('stretch_minutes') and not svc.has_logged_stretch(session):
        details.append(f"- 练后拉伸 {session['stretch_minutes']} 分钟")
    details += ['\n**计划复核依据**', LABELS[result['decision']], result['reason'], *result['changes']]
    if adopted:
        details += ['\n**按既有规则采用的下次目标**', *adopted]
    conn.execute("INSERT INTO session_report(session_id,status,content,revision,details,coach_job_id,generated_date) VALUES (?,'ready',?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET status='ready',content=excluded.content,revision=excluded.revision,details=excluded.details,coach_job_id=excluded.coach_job_id,generated_date=excluded.generated_date",
                 (job['source_id'], text, session['revision'], '\n'.join(details), job['id'], svc.today()))


def _complete(job, token, analysis):
    stale = False
    with db.connect() as conn:
        svc._write_lock(conn)
        found = conn.execute('SELECT * FROM coach_job WHERE id=?', (job['id'],)).fetchone()
        if not found:
            return False
        live = dict(found)
        if live['status'] != 'running' or live['claim_token'] != token:
            return False
        snapshot = json.loads(job['snapshot'])
        current = capture(conn, job['source_id'], snapshot['feedback'])
        if digest(current) != job['input_hash']:
            conn.execute("UPDATE coach_job SET status='superseded',claim_token='',error='输入已变化，重新复评' WHERE id=?", (job['id'],))
            if job['kind'] == 'report':
                conn.execute("UPDATE session_report SET status='outdated' WHERE session_id=? AND coach_job_id=?", (job['source_id'], job['id']))
            stale = True
        else:
            decision, reason, candidate, changes = 'kept', analysis.reason, None, []
            previous = conn.execute('SELECT * FROM coach_plan_version WHERE event_key=?', (job['event_key'],)).fetchone()
            historical = bool(snapshot['session'] and snapshot['recent'] and snapshot['session']['id'] != snapshot['recent'][0]['id'])
            if previous:
                if previous['status'] == 'applied' and _same_plan(current['program'], json.loads(previous['after_plan'])):
                    decision, reason = 'adjusted', '本次数据对应的调整已经保存，重复生成不会再次修改。'
                else:
                    reason = '本次数据的调整已处理或撤销，保持现在的计划，不重复采用。'
            elif historical:
                reason = '这是历史训练的复盘，保持当前计划。'
            elif analysis.decision == 'insufficient' or not snapshot['program']:
                decision = 'insufficient'
            elif analysis.plan is not None:
                candidate, changes = rules.validate(snapshot, analysis.plan)
                if changes:
                    decision = 'confirmation_required'
                    if (snapshot['policy']['enabled'] and snapshot['policy']['auto_apply']
                            and analysis.decision == 'adjust' and rules.automatic(snapshot, candidate)):
                        if _apply(conn, job, snapshot, candidate, automatic=True):
                            decision = 'adjusted'
                        else:
                            reason = '同一组训练依据已经采用过调整，进一步修改请确认。' + reason
                else:
                    reason = '复核后没有需要改变的安排。' + reason
            if snapshot.get('equipment_known') and rules.conflicts(snapshot['program'], snapshot['equipment']) and decision in ('kept', 'insufficient'):
                decision = 'insufficient'
                reason = '发现器材冲突，请先查看并处理：' + '；'.join(rules.conflicts(snapshot['program'], snapshot['equipment']))
            result = {'summary': analysis.summary, 'attention': analysis.attention, 'decision': decision,
                      'reason': reason, 'candidate': candidate, 'changes': changes}
            conn.execute("UPDATE coach_job SET status='ready',result=?,claim_token='',lease_until=0,error='' WHERE id=?", (dumps(result), job['id']))
            _write_report(conn, job, result)
    if stale:
        with db.connect() as conn:
            svc._write_lock(conn)
            _queue(conn, job['kind'], job['source_id'], 'input_changed', manual=bool(job['manual']), feedback=json.loads(job['snapshot'])['feedback'])
    return not stale


def run_one(job_id=None, include_delayed=False):
    token = uuid.uuid4().hex
    with db.connect() as conn:
        svc._write_lock(conn)
        conn.execute("UPDATE coach_job SET status=CASE WHEN attempts<? THEN 'queued' ELSE 'failed' END,claim_token='',lease_until=0 WHERE status='running' AND lease_until<?", (MAX_ATTEMPTS, time.time()))
        conn.execute("UPDATE session_report SET status='failed' WHERE status='pending' AND coach_job_id IN (SELECT id FROM coach_job WHERE status='failed')")
        sql = "SELECT * FROM coach_job WHERE status='queued' AND attempts<?"
        args = [MAX_ATTEMPTS]
        if not include_delayed:
            sql += ' AND available_at<=?'
            args.append(time.time())
        if job_id is not None:
            sql += ' AND id=?'
            args.append(job_id)
        row = conn.execute(sql + ' ORDER BY id LIMIT 1', args).fetchone()
        if not row:
            return False
        job = dict(row)
        conn.execute("UPDATE coach_job SET status='running',attempts=attempts+1,claim_token=?,lease_until=? WHERE id=?", (token, time.time() + LEASE_SECONDS, job['id']))
    try:
        from . import ai_config
        ai_config.current()  # Before consuming automatic review quota or contacting a provider.
        if job['source_id']:
            facts.after_change(job['source_id'])
        # Facts may have synchronized after the service queued the event. Refresh
        # before paying for analysis, without rewriting an immutable input snapshot.
        with db.connect() as conn:
            svc._write_lock(conn)
            live = conn.execute('SELECT * FROM coach_job WHERE id=?', (job['id'],)).fetchone()
            if not live or live['status'] != 'running' or live['claim_token'] != token:
                return True
            old_input = json.loads(job['snapshot'])
            current = capture(conn, job['source_id'], old_input['feedback'])
            if digest(current) != job['input_hash']:
                conn.execute("UPDATE coach_job SET status='superseded',claim_token='',error='输入已变化，重新复评' WHERE id=?", (job['id'],))
                _queue(conn, job['kind'], job['source_id'], 'input_changed', manual=bool(job['manual']), feedback=old_input['feedback'])
                return True
            if not job['manual']:
                used = conn.execute('SELECT calls FROM coach_usage WHERE date=?', (svc.today(),)).fetchone()
                if (used['calls'] if used else 0) >= AUTO_DAILY_LIMIT:
                    conn.execute("UPDATE coach_job SET status='failed',claim_token='',lease_until=0,error='今天自动复评已达上限，可以手动重试' WHERE id=?", (job['id'],))
                    if job['kind'] == 'report':
                        conn.execute("UPDATE session_report SET status='failed' WHERE session_id=? AND coach_job_id=?", (job['source_id'], job['id']))
                    return True
                conn.execute('INSERT INTO coach_usage(date,calls) VALUES (?,1) ON CONFLICT(date) DO UPDATE SET calls=calls+1', (svc.today(),))
        _complete(job, token, analyze(json.loads(job['snapshot'])))
    except Exception as error:
        # Never log the snapshot, upstream exception text, validation values or model output.
        log.warning('coach review did not complete (%s)', type(error).__name__)
        with db.connect() as conn:
            svc._write_lock(conn)
            found = conn.execute('SELECT * FROM coach_job WHERE id=?', (job['id'],)).fetchone()
            if not found:
                return True
            live = dict(found)
            if live['status'] == 'running' and live['claim_token'] == token:
                from . import ai
                from .ai_config import AIConfigError
                quota = isinstance(error, ai.QuotaExceeded)
                configuration = isinstance(error, AIConfigError)
                blocked_config = configuration and error.code in {
                    'ai_configuration_required', 'ai_storage_unavailable', 'ai_vision_disabled', 'ai_invalid_endpoint',
                    'ai_invalid_config', 'ai_key_required', 'ai_credentials_rejected', 'ai_tools_required', 'ai_invalid_provider_config'}
                exhausted = quota or blocked_config or live['attempts'] >= MAX_ATTEMPTS
                message = (str(error) + '；处理后可在报告或复核页重试') if configuration else (
                    '今天的 AI 额度不足，额度恢复后可手动重试' if quota else '复评未完成，可以稍后重试')
                conn.execute("UPDATE coach_job SET status=?,available_at=?,claim_token='',lease_until=0,error=? WHERE id=?",
                             ('failed' if exhausted else 'queued', time.time() + 30 * live['attempts'], message, job['id']))
                if job['kind'] == 'report':
                    conn.execute("UPDATE session_report SET status=? WHERE session_id=? AND coach_job_id=?", ('failed' if exhausted else 'pending', job['source_id'], job['id']))
    return True


def generate_report(session_id, force=False):
    facts.after_change(session_id)
    job_id = enqueue_report(session_id, manual=force, force=force)
    if job_id is None:
        raise svc.NotFound('训练尚未完成')
    run_one(job_id, include_delayed=True)
    report = svc.get_report(session_id)
    if not report or report['status'] != 'ready':
        raise RuntimeError('训练复评尚未完成') from None
    return report['content']


def act(job_id, action):
    with db.connect() as conn:
        svc._write_lock(conn)
        job = _row(conn, job_id)
        result = json.loads(job['result'])
        if action == 'undo':
            version = conn.execute('SELECT * FROM coach_plan_version WHERE event_key=?', (job['event_key'],)).fetchone()
            current = capture(conn)
            if not version or version['status'] != 'applied' or not _same_plan(current['program'], json.loads(version['after_plan'])):
                raise svc.Conflict('计划已变化，不能直接撤销，请重新复评')
            previous = json.loads(version['before_plan'])
            # Restore only a plan still compatible with the current user's constraints.
            restored = copy.deepcopy(previous)
            for day in restored['days']:
                day.setdefault('focus', '')
                for ex in day['exercises']:
                    ex.update(rules.normalized(ex), catalog_id=rules.resolve(ex) or '')
            rules.validate(current, rules.Plan.model_validate({k: restored[k] for k in ('name', 'description', 'days')}))
            _store_plan(conn, version['program_id'], previous)
            conn.execute("UPDATE coach_plan_version SET status='undone',undone_at=? WHERE id=?", (clock.stamp(), version['id']))
            result.update(decision='undone', reason='已撤销本次调整，之后新建的训练使用恢复后的安排。')
            for related in conn.execute("SELECT * FROM coach_job WHERE event_key=? AND status='ready'", (job['event_key'],)).fetchall():
                related_result = json.loads(related['result'])
                related_result.update(decision=result['decision'], reason=result['reason'])
                conn.execute('UPDATE coach_job SET result=? WHERE id=?', (dumps(related_result), related['id']))
                _write_report(conn, related, related_result)
        else:
            if job['status'] != 'ready' or result.get('decision') != 'confirmation_required':
                raise svc.Conflict('这项建议已处理，请刷新')
            snapshot = json.loads(job['snapshot'])
            current = capture(conn, job['source_id'], snapshot['feedback'])
            if digest(current) != job['input_hash']:
                raise svc.Conflict('资料或计划已变化，请重新复评')
            if action == 'apply':
                checked, _ = rules.validate(current, rules.Plan.model_validate(result['candidate']))
                if not _apply(conn, job, current, checked):
                    raise svc.Conflict('本次数据对应的调整已处理')
                result.update(decision='adjusted', reason='已按你确认的建议保存，之后新建的训练生效。')
            elif action == 'discard':
                result.update(decision='discarded', reason='保持现有计划，不采用这项建议。')
            else:
                raise ValueError('不支持的复评操作')
        conn.execute('UPDATE coach_job SET result=? WHERE id=?', (dumps(result), job_id))
        _write_report(conn, job, result)
    return view(job_id)


class Worker:
    def __init__(self, prepare):
        self.prepare = prepare
        self.stop_event = threading.Event()
        self.thread = None

    def paths(self):
        from . import users
        yield Path(db.DB_PATH)
        for name in users.load():
            if re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}', name):
                path = Path(users.db_path(name))
                if path.resolve().parent == users.USERS_DIR.resolve():
                    yield path

    def tick(self):
        for path in self.paths():
            if self.stop_event.is_set():
                break
            if not path.is_file():
                continue
            token = db._current.set(str(path))
            try:
                self.prepare(str(path))
                saved = svc.get_setting('timezone') or clock.DEFAULT_TZ
                try:
                    zone = clock.parse_zone(saved)
                except ValueError:
                    zone = clock.parse_zone(clock.DEFAULT_TZ)
                with clock.using(zone):
                    weekly_tick()
                    run_one()
            except Exception as error:
                log.warning('coach worker account check failed (%s)', type(error).__name__)
            finally:
                db._current.reset(token)

    def start(self):
        if os.environ.get('EVOLVE_COACH_WORKER_ENABLED', '1') == '0':
            return
        self.thread = threading.Thread(target=self.loop, name='evolve-coach-review', daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as error:
                # Registry discovery can fail before the per-account guard. Keep
                # the daemon alive so a corrected registry needs no server restart.
                log.warning('coach worker discovery failed (%s)', type(error).__name__)
            self.stop_event.wait(POLL_SECONDS)

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
