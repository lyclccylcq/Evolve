"""固定计划改重后的单次跟进。只读训练事实，不调用模型或修改处方。"""
import json

from . import clock, db, session_reader, training_review as facts, workout


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def retire_changed(conn, program):
    """处方一旦被替换便停止跟进，之后手工调回同一重量也不重启旧决定。"""
    valid = {facts.template_sig(program['id'], ex)
             for day in program['days'] for ex in day['exercises']} if program else set()
    stale = [(row['template_sig'],) for row in conn.execute(
        "SELECT DISTINCT template_sig FROM coach_weight_followup WHERE state!='retired'")
        if row['template_sig'] not in valid]
    conn.executemany("UPDATE coach_weight_followup SET state='retired' WHERE template_sig=?", stale)


def remember(conn, version_id, snapshot, candidate, weight_review):
    """与确认共用写事务。用已有训练的最大编号排除确认前已开练的训练，包括同一秒开始的情况。"""
    before = snapshot['program']
    gaps = {g['template_sig']: g for g in snapshot.get('weight_gaps', [])} if weight_review else {}
    last_session = conn.execute('SELECT COALESCE(MAX(id),0) FROM session').fetchone()[0]
    saved = set()
    for old_day, new_day in zip(before['days'], candidate['days']):
        for old, new in zip(old_day['exercises'], new_day['exercises']):
            count, reps, weight, _, _, kind = workout.targets(new)
            old_count, old_reps, previous, _, _, old_kind = workout.targets(old)
            if (kind != 'strength' or (kind, new['name'], count, reps) != (old_kind, old['name'], old_count, old_reps)
                    or min(previous, weight) <= 0 or previous == weight
                    or '辅助' in new['name'] or '助力' in new['name']):
                continue
            old_sig = facts.template_sig(before['id'], old)
            sig = facts.template_sig(before['id'], new)
            bounds = facts._rep_range(reps)
            if sig in saved or not bounds:
                continue
            gap = gaps.get(old_sig)
            source = snapshot['session']
            if gap:
                previous = gap['target_weight']  # 记录用户当时实际看到的目标，可能含已采用的进阶。
                source = next((s for s in snapshot['recent'] if s['date'] == gap['date']
                               and any(e['name'] == gap['exercise'] for e in s['exercises'])), None)
            decision = dict(exercise=new['name'], previous_weight=previous, target_weight=weight,
                            target_sets=count, target_reps=reps, min_reps=bounds[0],
                            confirmed_on=clock.today().isoformat(),
                            basis='working_sets' if gap else 'confirmed_plan')
            if gap:
                decision.update(evidence_date=gap['date'], evidence_sets=gap['sets'])
            conn.execute("UPDATE coach_weight_followup SET state='retired' WHERE template_sig=? AND state!='retired'", (sig,))
            conn.execute("""INSERT INTO coach_weight_followup
                (version_id,template_sig,decision,after_session_id,source_id,source_revision)
                VALUES (?,?,?,?,?,?)""", (version_id, sig, _json(decision), last_session,
                                         source and source['id'], source and source['revision']))
            saved.add(sig)
    return bool(saved)


def _evaluate(decision, sets):
    count = decision['target_sets']
    work = sets[-count:]
    floor = min(s['weight'] for s in work)
    met = sum(s['weight'] >= decision['target_weight'] and s['reps'] >= decision['min_reps'] for s in work)
    peak_rpe = max((s['rpe'] for s in work if s['rpe'] is not None), default=None)
    if len(work) < count or floor <= 0:
        outcome = 'incomplete'
    elif met < count:
        outcome = 'below'
    elif peak_rpe is not None and peak_rpe >= 9:
        outcome = 'hard'
    else:
        outcome = 'met'
    return dict(outcome=outcome, recorded_sets=len(work), met_sets=met, minimum_weight=floor, peak_rpe=peak_rpe)


_ACTIVE = """SELECT f.* FROM coach_weight_followup f
             JOIN coach_plan_version v ON v.id=f.version_id AND v.status='applied'
             JOIN program p ON p.id=v.program_id AND p.active=1
             WHERE f.state!='retired'"""


def observe(conn, session_id):
    """在训练完成或更正的写事务里登记。重复生成报告不会再消耗一次跟进。"""
    rows = conn.execute(_ACTIVE + """ AND (f.source_id=? OR f.session_id=? OR
        (f.after_session_id<? AND f.state IN ('waiting','partial') AND COALESCE(f.session_id,0)<?))""",
                        (session_id,) * 4).fetchall()
    if not rows:
        return
    session = dict(conn.execute("SELECT * FROM session WHERE id=? AND status='done'", (session_id,)).fetchone())
    moves = session_reader.exercise_rows(conn, [session_id])[session_id]
    revision = facts.session_revision(session, moves)
    for row in rows:
        key = (row['version_id'], row['template_sig'])
        if row['source_id'] == session_id:
            if revision != row['source_revision']:
                conn.execute("UPDATE coach_weight_followup SET state='retired' WHERE version_id=? AND template_sig=?", key)
            continue
        if row['session_id'] == session_id and row['revision'] == revision:
            continue
        decision = json.loads(row['decision'])
        sets = next((sets for ex, sets in moves if sets and ex['prescription_sig'] == row['template_sig']
                     and ex['target_source'] in ('template', 'adopted')
                     and ex['target_weight'] == decision['target_weight']), None)
        if not sets:
            if row['session_id'] == session_id:
                conn.execute("""UPDATE coach_weight_followup SET state='waiting',session_id=NULL,revision=NULL,
                    observation=NULL WHERE version_id=? AND template_sig=?""", key)
            continue
        observation = _evaluate(decision, sets)
        observation['observed_on'] = session['date']
        state = 'partial' if observation['outcome'] == 'incomplete' else 'checked'
        conn.execute("""UPDATE coach_weight_followup SET state=?,session_id=?,revision=?,observation=?
            WHERE version_id=? AND template_sig=?""", (state, session_id, revision, _json(observation), *key))


def for_session(conn, session):
    """复评快照只取当前版本的结论，不携带内部标识、旧报告或历史聊天。"""
    rows = conn.execute(_ACTIVE + " AND f.session_id=? AND f.revision=? ORDER BY f.version_id,f.template_sig",
                        (session['id'], session['revision']))
    return [json.loads(r['decision']) | json.loads(r['observation']) for r in rows]


def describe(item):
    change = f"{item['exercise']}上次从{item['previous_weight']:g}kg调到{item['target_weight']:g}kg。"
    count, minimum = item['target_sets'], item['min_reps']
    outcome = item.get('outcome')
    if not outcome:
        return change + f"下次按相同安排核对{count}组，每组至少{minimum}次。"
    if outcome == 'incomplete':
        return change + f"这次有重量记录的工作组不足{count}组，暂时无法判断。"
    if outcome == 'below':
        return change + f"这次{count}组中有{item['met_sets']}组达到{item['target_weight']:g}kg×{minimum}次。"
    detail = f"最高RPE为{item['peak_rpe']:g}，用力程度偏高。" if outcome == 'hard' else f"每组至少{minimum}次。"
    return change + f"这次{count}组均达标，" + detail


def feedback(items, *, guide=False):
    lines = [describe(item) for item in items]
    if guide:
        outcomes = {item['outcome'] for item in items}
        if 'below' in outcomes:
            lines.append('这次是有意减量、时间不够，还是新重量做起来吃力？')
        elif 'incomplete' in outcomes:
            lines.append('如果有漏记，补齐后我会重新核对。')
        elif 'hard' in outcomes:
            lines.append('下次记一下最后一组还剩多少余力。')
        else:
            lines.append('先保持这个重量，下次留意最后一组还有多少余力。')
    return '\n'.join(lines)


def coach_context():
    with db.read_snapshot() as conn:
        rows = conn.execute(_ACTIVE + " ORDER BY f.state='checked',f.version_id DESC,f.template_sig LIMIT 12").fetchall()
    lines = []
    for row in rows:
        item = json.loads(row['decision']) | json.loads(row['observation'] or '{}')
        basis = (f"依据{item['evidence_date']}最后{item['evidence_sets']}组的最低重量" if 'evidence_date' in item
                 else '计划复核后确认')
        when = item.get('observed_on', '待复核')
        lines.append(f"{item['confirmed_on']}用户确认（{basis}），{when}：{describe(item)}")
    return '\n'.join(lines)
