"""Durable per-account short reports and version-checked future-plan reviews.

Network analysis happens outside write transactions. Only the host's atomic receipt
may say that a proposal was applied. Stored input belongs to a review, not AI memory.
"""
import copy
from datetime import date
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
import uuid

from . import clock, db, goals, plan_history, plan_constraints as rules, services as svc, training_review as facts, weight_followup
from .coach_feedback import ai_opinion, short_feedback
from .review_queue import (
    POLICY_KEY, capture, digest, dumps, enqueue, enqueue_report, policy, queue_plan, queue_report,
    reviewed_gaps, same_plan, weight_gap_description, write_report,
)

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
AUTO_DAILY_LIMIT = 6
LEASE_SECONDS = 300
POLL_SECONDS = 5


def set_policy(enabled: bool, auto_apply: bool):
    if type(enabled) is not bool or type(auto_apply) is not bool:
        raise ValueError('复评设置须为开关值')
    with db.connect() as conn:
        db.write_lock(conn)
        conn.execute('INSERT INTO app_setting(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                     (POLICY_KEY, dumps({'enabled': enabled, 'auto_apply': auto_apply and enabled})))
        if enabled:
            queue_plan(conn, 'settings')
    return view()


def _row(conn, job_id):
    row = conn.execute('SELECT * FROM coach_job WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise svc.NotFound('复评不存在')
    return dict(row)


def _needs_weight_review(snapshot, result):
    return (result.get('decision') == 'confirmation_required' and not result.get('ai_review')
            and bool(snapshot.get('weight_gaps') or snapshot.get('weight_followups')))


def job_view(conn, row):
    result = json.loads(row['result'])
    receipt = conn.execute('SELECT id,status,after_plan FROM coach_plan_version WHERE event_key=?', (row['event_key'],)).fetchone()
    snapshot = json.loads(row['snapshot'])
    try:
        current = capture(conn, row['source_id'], snapshot['feedback'])
        is_current = digest(current) == row['input_hash']
    except svc.NotFound:
        current, is_current = {'program': None}, False
    if _needs_weight_review(snapshot, result):
        is_current = False
    assessment = result.get('ai_review') if row['status'] == 'ready' else None
    reason = result.get('reason', '')
    checks = snapshot.get('weight_followups', []) if row['status'] == 'ready' else current.get('weight_followups', [])
    if assessment:
        opinion = ai_opinion(result, detailed=True)
        reason = opinion if reason == assessment['reason'] else opinion + '\n\n计划处理\n' + reason
    elif row['status'] == 'ready':
        reason = '旧版复核，重新评估可查看 AI 判断。\n' + reason
    if checks and row['status'] == 'ready':
        reason += '\n\n记录核对\n' + weight_followup.feedback(checks)
    return {'id': row['id'], 'status': row['status'], 'trigger': row['trigger'],
            'session_id': row['source_id'] or None, 'attempts': row['attempts'],
            'created_at': row['created_at'], 'error': row['error'], 'ai_review': assessment,
            'decision': result.get('decision', ''), 'reason': reason, 'weight_followups': checks,
            'summary': result.get('summary', ''), 'attention': result.get('attention', ''),
            'changes': result.get('changes', []), 'is_current': is_current,
            'can_apply': is_current and row['status'] == 'ready' and result.get('decision') == 'confirmation_required',
            'can_undo': bool(row['status'] == 'ready' and receipt and receipt['status'] == 'applied' and same_plan(current['program'], json.loads(receipt['after_plan'])))}


def report_with_review(session_id):
    # 重新生成会复用任务编号，正文和 AI 结果必须来自同一版数据。
    with db.read_snapshot() as conn:
        row = conn.execute('SELECT * FROM session_report WHERE session_id=?', (session_id,)).fetchone()
        if not row:
            return None
        report = dict(row)
        if report.get('coach_job_id') and report['status'] != 'outdated':
            try:
                report['review'] = job_view(conn, _row(conn, report['coach_job_id']))
            except svc.NotFound:
                report['status'] = 'outdated'
        return report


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
        db.write_lock(conn)
        job_id = enqueue(conn, 'plan', 0, 'manual', manual=True, force=True)
        if job_id is None:
            raise svc.NotFound('还没有周计划，请先让教练制定计划')
    return view(job_id)


def weekly_tick():
    with db.connect() as conn:
        db.write_lock(conn)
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
summary 最多 32 字。独立对照目标、逐组记录和反馈，判断今天的负荷是否合适，带上判断依据。
禁止复述训练项目、组数、时长、完成情况或泛泛表扬。只点评一个动作，用它的名字，说人话。
attention 最多 28 字。只给一个针对刚才判断、下次能直接试的小调整。不报新重量，不复述第一句。
例如「卧推后半程掉得快，开头可能太拼了。」「下次第一组留一两次余力。」要看记录，不照搬示例。
没记录不等于没做。不能从数字推断动作标准、疼痛或疲劳。没有 session 时只说本次计划变化。
依据本次目标/实际、RPE、用户当日反馈、近期记录、资料、当前器材和周计划判断是否需要调整。
weight_followups 是用户确认固定计划改重后，首次按新安排训练的工作组核对结果。优先复核它，reason 解释下一步，避免重复数字。
met 表示各组达到新目标，hard 表示达标但有组 RPE 偏高，below 表示未全部达标，incomplete 表示记录不足，不能判定失败。
结合备注和反馈判断是否暂时减量。不得因单次达标叠加进阶，不要根据记录缺失推断能力下降。新的改动仍需用户确认。
weight_gaps 表示实际负重明显偏离固定计划。direction 为 down 时工作组偏轻，其余为偏重。区分工作组、热身和单组峰值。
下调复核可包含高 RPE，不因用力程度高就忽略差距或另作自动减量。working_weight 为空时不推算新重量。
如有 weight_gaps 或 weight_followups，必须在 weight_reviews 逐个动作判断。同名合并，exercise 原样照抄，每个名字恰好一次。
verdict 为 keep（保留当前重量）、adjust（建议改重）或 insufficient（依据不足）。reason 用一句话解释依据及下一步。
达标和相差 10 kg 都只是线索。结合工作组、RPE、近期表现和当天反馈判断，不能只复述数字。记录不足时指出缺什么。
偏差项只有明确建议采用 working_weight 时才选 adjust。全周无需重排时顶层 decision 返回 keep，plan 返回 null。
仅当回访动作确需另调且没有偏差项时，才用完整候选计划说明变动。不要再叠加进阶或重写无关安排。
若有不适、刻意减量、用户要求保留或记录口径矛盾，返回 insufficient 并在 reason 说明。器材冲突优先解决。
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


def _as_plan(program):
    plan = {k: copy.deepcopy(program[k]) for k in ('name', 'description', 'days')}
    for day in plan['days']:
        day.setdefault('focus', '')
        for ex in day['exercises']:
            ex.update(rules.normalized(ex), catalog_id=rules.resolve(ex) or '')
    return rules.Plan.model_validate(plan)


def _weight_plan(snapshot):
    """按当前模板签名生成精确的改重建议，绝不自动采用或把一组峰值写到整周。"""
    program = snapshot['program']
    weights, reasons = {}, []
    for gap in snapshot['weight_gaps']:
        name, weight = gap['exercise'], gap['working_weight']
        if weight is None:
            reasons.append(f"{name}{weight_gap_description(gap)}，但{gap['reason']}。")
            continue
        weights[gap['template_sig']] = weight
        reasons.append(f"{gap['date']} {name}目标 {gap['target_weight']:g}kg，"
                       f"最后 {gap['sets']} 组都达到目标次数，最低 {weight:g}kg。")
    reason = ''.join(reasons)
    if not weights:
        return None, [], reason
    candidate = {k: copy.deepcopy(program[k]) for k in ('name', 'description', 'days')}
    active = {t['template_sig'] for t in snapshot['next_targets']}
    for day in candidate['days']:
        for ex in day['exercises']:
            sig = facts.template_sig(program['id'], ex)
            if sig in weights:
                ex['weight'] = weights[sig]
                if facts.template_sig(program['id'], ex) in active:
                    return None, [], reason + '修改后会套用另一项已生效的进阶重量，请先核对固定计划。'
    try:
        _, changes = rules.validate(snapshot, _as_plan(candidate))
    except ValueError:
        return None, [], reason + '当前周计划未通过校验，请核对动作、器材和可用时间后重新评估。'
    # 原样保留其他处方，不能把校验时补齐的默认值或目录编号写进未改动的天。
    return candidate, changes, reason + '请核对单位，以及记录的是单侧重量还是总重。确认后只修改每周相同安排的重量。'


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
    try:
        candidate = _as_plan(plan)
        rules.validate(snapshot, candidate)
    except ValueError:
        return None
    return candidate, '按现在能用的器材，建议把' + '，'.join(dict.fromkeys(swaps)) + '。'


def analyze(snapshot):
    from . import ai
    names = {item['exercise'] for key in ('weight_gaps', 'weight_followups') for item in snapshot.get(key, [])}
    schema = rules.WeightAnalysis if names else rules.Analysis
    tool = {'type': 'function', 'name': 'review_training', 'description': '训练简报与未来计划复核',
            'parameters': schema.model_json_schema(), 'strict': True}
    payload = snapshot | {'available_exercises': rules.catalog_for_model(snapshot['equipment']),
                          'equipment_conflicts': rules.conflicts(snapshot['program'], snapshot['equipment'])
                          if snapshot['equipment_known'] else [],
                          'review_date': svc.today(), 'user_timezone': clock.zone().key}
    goal = goals.status(snapshot["profile"], snapshot["strength"])
    if goal:
        payload["current_goal"] = goal
    resp = ai._complete([{'role': 'system', 'content': PROMPT + (goals.COACH_RULES if goal else "")},
                         {'role': 'user', 'content': dumps(payload)}], tools=[tool],
                        tool_choice={'type': 'function', 'name': tool['name']},
                        parallel_tool_calls=False, max_output_tokens=6000, timeout=60)
    calls = ai._function_calls(resp)
    if len(calls) != 1 or calls[0].name != tool['name']:
        raise ValueError('复评没有返回结构化结果')
    parsed = schema.model_validate_json(calls[0].arguments)
    if (parsed.decision in ('keep', 'insufficient')) != (parsed.plan is None):
        raise ValueError('复评决定与候选计划不一致')

    def clean(value):
        text, _ = ai.read_only_reply(value)
        text = ' '.join(re.sub(r'[*#>]', '', text).split())
        if not text:
            raise ValueError('缺少有效复核内容')
        return text

    for field in ('summary', 'attention', 'reason'):
        setattr(parsed, field, clean(getattr(parsed, field)))
    if names:
        if len(parsed.weight_reviews) != len(names) or {w.exercise for w in parsed.weight_reviews} != names:
            raise ValueError('重量复核与动作不匹配')
        for item in parsed.weight_reviews:
            item.reason = clean(item.reason)
            if len(item.reason) < 4:
                raise ValueError('缺少重量判断依据')
    return parsed


def _check_retained_weights(program, candidate, votes):
    protected = {w['exercise'] for w in votes if w['verdict'] != 'adjust'}

    def targets(week):
        return [(i, ex['name'], ex.get('weight', 0)) for i, day in enumerate(week['days'])
                for ex in day['exercises'] if ex['name'] in protected]

    if targets(program) != targets(candidate):
        raise ValueError('候选计划与重量复核不一致')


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
    with plan_history.review(conn, job['id']):
        _store_plan(conn, before['id'], after)
    return conn.execute('INSERT INTO coach_plan_version(job_id,event_key,evidence_key,program_id,before_plan,after_plan,created_at) VALUES (?,?,?,?,?,?,?)',
                        (job['id'], job['event_key'], evidence_key, before['id'], dumps(before), dumps(after), clock.stamp())).lastrowid


def _complete(job, token, analysis):
    stale = False
    with db.connect() as conn:
        db.write_lock(conn)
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
            conflicts = rules.conflicts(snapshot['program'], snapshot['equipment']) if snapshot.get('equipment_known') else []
            votes = [w.model_dump() for w in getattr(analysis, 'weight_reviews', [])]
            assessment = {'completed_at': clock.stamp(), 'reason': analysis.reason, 'weight_reviews': votes}
            gaps = reviewed_gaps(snapshot, assessment)
            weight_review = False
            # 器材替换只是一项待确认建议。保留模型原本的分析，不能把本地替换理由署为 AI。
            if conflicts and (votes or not analysis.plan or rules.conflicts(analysis.plan.model_dump(), snapshot['equipment'])):
                replacement = _venue_plan(snapshot)
                if replacement:
                    analysis.plan, reason = replacement
                    analysis.decision = 'confirm'
                else:
                    analysis.plan, analysis.decision = None, 'insufficient'
            if previous:
                if previous['status'] == 'applied' and same_plan(current['program'], json.loads(previous['after_plan'])):
                    decision, reason = 'adjusted', '本次数据对应的调整已经保存，重复生成不会再次修改。'
                else:
                    reason = '本次数据的调整已处理或撤销，保持现在的计划，不重复采用。'
            elif historical:
                reason = '这是历史训练的复盘，保持当前计划。'
            elif analysis.decision == 'insufficient' or not snapshot['program']:
                decision = 'insufficient'
            elif gaps and not conflicts:
                candidate, changes, reason = _weight_plan(snapshot | {'weight_gaps': gaps})
                weight_review = True
                decision = 'confirmation_required' if changes else 'insufficient'
            elif not conflicts and any(w['verdict'] == 'insufficient' for w in votes):
                decision = 'insufficient'
            elif snapshot.get('weight_gaps') and not conflicts:
                # 全周候选不能绕过逐项判断或工作组门槛。
                reason = '本次不调整固定计划重量。'
            elif analysis.plan is not None:
                candidate, changes = rules.validate(snapshot, analysis.plan)
                if votes and not conflicts:
                    _check_retained_weights(snapshot['program'], candidate, votes)
                if changes:
                    decision = 'confirmation_required'
                    if (not votes and snapshot['policy']['enabled'] and snapshot['policy']['auto_apply']
                            and goals.status(current["profile"], current["strength"]).get("state", "active") == "active"
                            and analysis.decision == 'adjust' and rules.automatic(snapshot, candidate)):
                        if _apply(conn, job, snapshot, candidate, automatic=True):
                            decision = 'adjusted'
                        else:
                            reason = '同一组训练依据已经采用过调整，进一步修改请确认。' + reason
                else:
                    reason = '复核后没有需要改变的安排。' + reason
            if conflicts and decision in ('kept', 'insufficient'):
                decision = 'insufficient'
                reason = '发现器材冲突，请先查看并处理：' + '；'.join(conflicts)
            result = {'summary': analysis.summary, 'attention': analysis.attention, 'decision': decision,
                      'reason': reason, 'candidate': candidate, 'changes': changes, 'weight_review': weight_review,
                      'ai_review': assessment}
            conn.execute("UPDATE coach_job SET status='ready',result=?,claim_token='',lease_until=0,error='' WHERE id=?", (dumps(result), job['id']))
            write_report(conn, job, result)
    if stale:
        with db.connect() as conn:
            db.write_lock(conn)
            enqueue(conn, job['kind'], job['source_id'], 'input_changed', manual=bool(job['manual']), feedback=json.loads(job['snapshot'])['feedback'])
    return not stale


def run_one(job_id=None, include_delayed=False):
    token = uuid.uuid4().hex
    with db.connect() as conn:
        db.write_lock(conn)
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
            db.write_lock(conn)
            live = conn.execute('SELECT * FROM coach_job WHERE id=?', (job['id'],)).fetchone()
            if not live or live['status'] != 'running' or live['claim_token'] != token:
                return True
            old_input = json.loads(job['snapshot'])
            current = capture(conn, job['source_id'], old_input['feedback'])
            if digest(current) != job['input_hash']:
                conn.execute("UPDATE coach_job SET status='superseded',claim_token='',error='输入已变化，重新复评' WHERE id=?", (job['id'],))
                enqueue(conn, job['kind'], job['source_id'], 'input_changed', manual=bool(job['manual']), feedback=old_input['feedback'])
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
            db.write_lock(conn)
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


def undo_plan(revision):
    with db.write_batch() as conn:
        row = plan_history.latest(conn, revision)
        if row["review_id"] is not None:
            # 与复评详情走同一条校验、报告更新和防重复采用路径。
            act(row["review_id"], "undo")
        else:
            plan_history.restore(conn, row)
        return {"changed": True, "message": "已恢复到上一次修改前的计划。已有训练记录保持不变。"}


def act(job_id, action):
    with db.connect() as conn:
        db.write_lock(conn)
        job = _row(conn, job_id)
        result = json.loads(job['result'])
        if action == 'undo':
            version = conn.execute('SELECT * FROM coach_plan_version WHERE event_key=?', (job['event_key'],)).fetchone()
            current = capture(conn)
            if not version or version['status'] != 'applied' or not same_plan(current['program'], json.loads(version['after_plan'])):
                raise svc.Conflict('计划已变化，不能直接撤销，请重新复评')
            previous = json.loads(version['before_plan'])
            # Restore only a plan still compatible with the current user's constraints.
            rules.validate(current, _as_plan(previous))
            _store_plan(conn, version['program_id'], previous)
            weight_followup.retire_changed(conn, previous)
            original = _row(conn, version['job_id'])
            if json.loads(original['result']).get('weight_review'):
                facts.restore_weight_targets(conn, json.loads(original['snapshot']))
            conn.execute('DELETE FROM plan_snapshot WHERE review_id=?', (version['job_id'],))
            plan_history.mark_restore(conn)
            conn.execute("UPDATE coach_plan_version SET status='undone',undone_at=? WHERE id=?", (clock.stamp(), version['id']))
            result.update(decision='undone', reason='已撤销本次调整，之后新建的训练使用恢复后的安排。')
        else:
            if job['status'] != 'ready' or result.get('decision') != 'confirmation_required':
                raise svc.Conflict('这项建议已处理，请刷新')
            snapshot = json.loads(job['snapshot'])
            current = capture(conn, job['source_id'], snapshot['feedback'])
            if digest(current) != job['input_hash']:
                raise svc.Conflict('资料或计划已变化，请重新复评')
            if action == 'apply':
                if _needs_weight_review(snapshot, result):
                    raise svc.Conflict('旧版建议缺少逐项重量判断，请重新复评')
                if result.get('weight_review'):
                    gaps = reviewed_gaps(current, result.get('ai_review'))
                    checked, changes, _ = _weight_plan(current | {'weight_gaps': gaps})
                    if not changes or checked != result['candidate']:
                        raise svc.Conflict('目标重量已变化，请重新复评')
                else:
                    checked, _ = rules.validate(current, rules.Plan.model_validate(result['candidate']))
                version_id = _apply(conn, job, current, checked)
                if not version_id:
                    raise svc.Conflict('本次数据对应的调整已处理')
                result.update(decision='adjusted', reason='已按你确认的建议保存，之后新建的训练生效。')
                if weight_followup.remember(conn, version_id, current, checked, result.get('weight_review')):
                    result['followup_started'] = True
                    result['reason'] += '下次按同样安排练完，我会核对新重量的完成情况。'
            elif action == 'discard':
                result.update(decision='discarded', reason='保持现有计划，不采用这项建议。')
            else:
                raise ValueError('不支持的复评操作')
        if action == 'undo' or result.get('weight_review'):
            # 报告与单独复核可指向同一项建议。不要让另一个入口继续提示用户确认。
            for related in conn.execute("SELECT * FROM coach_job WHERE event_key=? AND status='ready' AND id!=?",
                                        (job['event_key'], job_id)).fetchall():
                other = json.loads(related['result'])
                if action != 'undo' and (not other.get('weight_review') or other['candidate'] != result['candidate']):
                    continue
                other.update(decision=result['decision'], reason=result['reason'],
                             followup_started=result.get('followup_started', False))
                conn.execute('UPDATE coach_job SET result=? WHERE id=?', (dumps(other), related['id']))
                write_report(conn, related, other)
        conn.execute('UPDATE coach_job SET result=? WHERE id=?', (dumps(result), job_id))
        write_report(conn, job, result)
    return view(job_id)


def _scheduled_work():
    """Read idle accounts once. The actual writers recheck eligibility under lock."""
    with db.read_snapshot() as conn:
        settings = dict(conn.execute(
            "SELECT key, value FROM app_setting WHERE key IN ('timezone','coach_last_week')"))
        try:
            zone = clock.parse_zone(settings.get('timezone') or clock.DEFAULT_TZ)
        except ValueError:
            zone = clock.parse_zone(clock.DEFAULT_TZ)
        with clock.using(zone):
            week = dumps(list(clock.today().isocalendar()[:2]))
        weekly = (settings.get('coach_last_week') != week and policy(conn)['enabled']
                  and conn.execute('SELECT 1 FROM program WHERE active=1 LIMIT 1').fetchone() is not None)
        now = time.time()
        ready = conn.execute("""SELECT 1 FROM coach_job
            WHERE (status='queued' AND attempts<? AND available_at<=?)
               OR (status='running' AND lease_until<?) LIMIT 1""", (MAX_ATTEMPTS, now, now)).fetchone()
        # run_one also repairs a report whose job previously failed.
        repair = not ready and conn.execute("""SELECT 1 FROM session_report r
            JOIN coach_job j ON j.id=r.coach_job_id
            WHERE r.status='pending' AND j.status='failed' LIMIT 1""").fetchone()
    return zone, weekly, bool(ready or repair)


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
                zone, weekly, ready = _scheduled_work()
                with clock.using(zone):
                    if weekly:
                        weekly_tick()
                    if ready:
                        from . import ai_dispatcher
                        try:
                            ai_dispatcher.dispatcher.submit(run_one, background=True).result()
                        except ai_dispatcher.Full:
                            # Durable work remains eligible on the next sweep.
                            continue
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
