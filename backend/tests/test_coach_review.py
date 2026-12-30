"""Synthetic behavior checks for combined reports, concurrency and plan receipts."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import FakeResponseClient, Script, TMP, ai, clock, db, fc, fresh_db, make_program, resp, svc  # noqa: E402
from app import ai_config, ai_protocol, coach_review as cr, equipment, plan_constraints as rules, training_review as facts  # noqa: E402
from test_stable_training import on, template_hash  # noqa: E402


def reply(decision='keep', plan=None, summary='前后组节奏相近，这次负荷可控。', attention='下次记一下末组体感。',
          reason='根据当前记录保持安排。', reviews=None):
    data = dict(summary=summary, attention=attention, decision=decision, reason=reason, plan=plan)
    if reviews is not None:
        data['weight_reviews'] = reviews
    return resp(fc('review_training', data, 'review-1'))


def vote(verdict='adjust', exercise='杠铃卧推', reason='工作组稳定，建议按实际负重核对。'):
    return dict(exercise=exercise, verdict=verdict, reason=reason)


def default_reply(job):
    """默认模型替身对有偏差的动作一律建议调整，包括应被服务端拦下的孤立峰值。"""
    with db.connect() as conn:
        snapshot = json.loads(conn.execute('SELECT snapshot FROM coach_job WHERE id=?', (job,)).fetchone()[0])
    votes = {f['exercise']: vote('keep', f['exercise'], '末组表现稳定，保留新重量。')
             for f in snapshot.get('weight_followups', [])}
    for gap in snapshot.get('weight_gaps', []):
        votes[gap['exercise']] = vote(exercise=gap['exercise'])
    return reply(reviews=list(votes.values()) if votes else None)


def candidate():
    program = copy.deepcopy(svc.get_active_program())
    program = {k: program[k] for k in ('name', 'description', 'days')}
    for day in program['days']:
        day.setdefault('focus', '')
        for ex in day['exercises']:
            ex.update(rules.normalized(ex), catalog_id=rules.resolve(ex) or '')
    return program


class CombinedReviewTests(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.program = make_program()
        svc.set_equipment(list(equipment.BY_ID))
        with db.connect() as conn:
            conn.execute('DELETE FROM coach_job')

    def train(self, day='2026-10-26', rpe=7, notes=None):
        with on(day):
            session = ai.plan_today()
            ex = next(e for e in session['exercises'] if e['name'] == '杠铃卧推')
            for _ in range(3):
                svc.log_set(ex['id'], 60, 8, rpe)
            svc.finish_session(session['id'], notes)
            facts.after_change(session['id'])
            job_id = cr.enqueue_report(session['id'])
        return session, job_id

    def run_job(self, job_id, output=None):
        script = Script(output or default_reply(job_id))
        with mock.patch.object(ai, '_complete', script):
            self.assertTrue(cr.run_one(job_id, include_delayed=True))
        return cr.view(job_id)['latest'], script

    def row(self, job_id):
        with db.connect() as conn:
            return dict(conn.execute('SELECT * FROM coach_job WHERE id=?', (job_id,)).fetchone())

    def test_short_report_and_structured_review_share_one_call(self):
        session, job_id = self.train()
        before = template_hash()
        result, script = self.run_job(job_id)
        report = svc.get_report(session['id'])
        self.assertEqual((result['status'], result['decision']), ('ready', 'kept'))
        self.assertEqual(report['status'], 'ready')
        self.assertEqual(len(script.calls), 1)
        self.assertEqual(script.calls[0]['tool_choice']['name'], 'review_training')
        self.assertIn('AI 复核', report['content'])
        self.assertIn('前后组节奏相近，这次负荷可控。\n下次记一下末组体感。', report['content'])
        self.assertNotIn('coaching_focus', json.loads(script.calls[0]['input'][1]['content']))
        self.assertNotIn('**', report['content'])
        self.assertLessEqual(len(report['content']), 64)
        self.assertIn('保持当前计划', report['details'])
        self.assertIn('记录了 3 组', report['details'])
        self.assertIn('60kg×8', report['details'])
        self.assertEqual(template_hash(), before)

    def test_feedback_is_snapshotted_before_chat_cleanup(self):
        with on('2026-10-26'):
            svc.add_chat_message('coach', 'user', '今天只有半小时，这段是合成反馈')
            session, job_id = self.train(notes='因为时间不足提前结束')
            svc.clear_chat('coach')
            svc.clear_chat(f"session-{session['id']}")
            _, script = self.run_job(job_id)
        payload = json.loads(script.calls[0]['input'][1]['content'])
        self.assertIn('合成反馈', json.dumps(payload['feedback'], ensure_ascii=False))
        self.assertEqual(payload['session']['notes'], '因为时间不足提前结束')
        self.assertEqual(payload['equipment'], sorted(equipment.BY_ID))
        self.assertIn('recent', payload)
        self.assertIn('next_targets', payload)
        self.assertIn('body_weight', payload)
        self.assertIn('minutes', payload['session'])
        self.assertEqual(payload['review_date'], '2026-10-26')
        self.assertEqual(payload['user_timezone'], 'Australia/Sydney')

    def test_actual_progression_is_preserved_and_not_applied_twice(self):
        self.train('2026-10-26')
        session, job_id = self.train('2026-10-30')
        self.run_job(job_id)
        self.assertIn('61.5kg', svc.get_report(session['id'])['content'])
        for _ in range(2):
            with mock.patch.object(ai, '_complete', Script(reply())):
                cr.generate_report(session['id'], force=True)
        with db.connect() as conn:
            targets = conn.execute("SELECT weight FROM next_target WHERE status='active'").fetchall()
        self.assertEqual([t['weight'] for t in targets], [61.5])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 60)

    def record_work_sets(self, sets, *, edit=False, day='2026-10-26'):
        with on(day):
            session = ai.plan_today()
            ex = session['exercises'][0]
            if edit:
                svc.update_exercise(ex['id'], {'weight': 65})
            for weight, reps, rpe in sets:
                svc.log_set(ex['id'], weight, reps, rpe)
            svc.finish_session(session['id'])
            facts.sync_session(session['id'])
            return session['id'], cr.enqueue_report(session['id'])

    def test_ten_kg_working_load_gap_is_inclusive_for_report_and_manual_review(self):
        cr.set_policy(True, True)
        _, job = self.record_work_sets([(70, 8, 8), (72.5, 8, 8), (70, 8, 8)])
        report, _ = self.run_job(job)
        self.assertTrue(report['can_apply'])
        manual, _ = self.run_job(cr.request_review()['latest']['id'])
        self.assertTrue(manual['can_apply'])
        self.assertEqual(manual['changes'], report['changes'])
        self.assertEqual(svc.get_active_program(), self.program)
        cr.act(job, 'apply')
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 70)

    def test_gap_uses_absolute_kg_and_the_lightest_working_set(self):
        for goal, weights, decision in [
                (100, [110, 110, 110], 'confirmation_required'),
                (100, [109.75, 109.75, 109.75], 'kept'),
                (100, [110, 109.75, 110], 'insufficient'),
                (20, [25, 25, 25], 'kept'),
                (20, [30, 30, 30], 'confirmation_required')]:
            with self.subTest(goal=goal, weights=weights):
                fresh_db()
                week = copy.deepcopy(self.program['days'])
                week[0]['exercises'][0]['weight'] = goal
                svc.set_program('工作组重量', '', week)
                _, job = self.record_work_sets([(w, 8, None) for w in weights])
                result, _ = self.run_job(job)
                self.assertEqual(result['decision'], decision)
                self.assertEqual(result['can_apply'], decision == 'confirmation_required')

    def test_gap_requires_complete_per_exercise_review_before_any_proposal(self):
        for votes in (None, [], [vote(), vote()], [vote(exercise='深蹲')], [vote(reason='已修改计划。')]):
            with self.subTest(votes=votes):
                self.setUp()
                sid, job = self.record_work_sets([(80, 8, 7)] * 3)
                latest, _ = self.run_job(job, reply(reviews=votes))
                self.assertEqual(latest['status'], 'queued')
                self.assertFalse(latest['can_apply'])
                self.assertIsNone(latest['ai_review'])
                self.assertEqual(svc.get_report(sid)['status'], 'pending')

    def test_model_can_decline_a_gap_in_either_direction(self):
        for weight in (40, 80):
            with self.subTest(weight=weight):
                self.setUp()
                sid, job = self.record_work_sets([(weight, 8, 7)] * 3)
                reason = '备注说这次器材与平时不同，重量不能直接比较。'
                plan = candidate()
                plan['days'][0]['exercises'][0]['weight'] = 57
                result, _ = self.run_job(job, reply('adjust', plan, reviews=[vote('keep', reason=reason)]))
                self.assertEqual(result['decision'], 'kept')
                self.assertFalse(result['can_apply'])
                self.assertIn(reason, svc.get_report(sid)['content'])
                self.assertIn(reason, result['reason'])
                with self.assertRaises(svc.Conflict):
                    cr.act(job, 'apply')
                self.assertEqual(svc.get_active_program(), self.program)

    def test_only_approved_gap_can_be_confirmed_and_the_original_opinion_survives(self):
        self.record_work_sets([(70, 8, 7)] * 3)
        self.record_work_sets([(60, 5, 7)] * 3, day='2026-10-28')
        job = cr.request_review()['latest']['id']
        votes = [vote(), vote('insufficient', '深蹲', '可能是减量日，需要确认当天安排。')]
        result, _ = self.run_job(job, reply(reviews=votes))
        self.assertTrue(result['can_apply'])
        self.assertEqual(len(result['changes']), 2)
        self.assertIn(votes[1]['reason'], result['reason'])
        applied = cr.act(job, 'apply')['latest']
        self.assertEqual(applied['ai_review'], result['ai_review'])
        week = svc.get_active_program()['days']
        self.assertEqual(week[0]['exercises'][0]['weight'], 70)
        self.assertEqual(week[2], self.program['days'][2])
        self.assertEqual(cr.act(job, 'undo')['latest']['ai_review'], result['ai_review'])
        self.assertEqual(svc.get_active_program(), self.program)

    def test_legacy_weight_proposal_needs_fresh_review_but_a_ready_cache_keeps_its_time(self):
        sid, job = self.record_work_sets([(70, 8, 7)] * 3)
        with on('2026-10-26', 11):
            ready, _ = self.run_job(job)
        with on('2026-10-26', 14), mock.patch.object(ai, '_complete') as provider:
            self.assertEqual(cr.enqueue_report(sid), job)
            self.assertEqual(cr.view(job)['latest']['ai_review'], ready['ai_review'])
            self.assertIn('2026-10-26 11:00', svc.get_report(sid)['details'])
            provider.assert_not_called()
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET result=json_remove(result, '$.ai_review') WHERE id=?", (job,))
        self.assertFalse(cr.view(job)['latest']['can_apply'])
        with self.assertRaises(svc.Conflict):
            cr.act(job, 'apply')
        self.assertEqual(svc.get_active_program(), self.program)
        self.assertEqual(cr.enqueue_report(sid, manual=True, force=True), job)
        self.assertTrue(self.run_job(job)[0]['can_apply'])

    def test_gap_respects_already_adopted_target(self):
        self.train()
        _, job = self.record_work_sets([(70, 8, 7)] * 3, day='2026-10-30')
        result, _ = self.run_job(job)
        self.assertEqual(result['decision'], 'kept')  # 进阶后已是 61.5 kg，相差 8.5 kg
        _, next_job = self.record_work_sets([(71.5, 8, None)] * 3, day='2026-11-02')
        self.assertTrue(self.run_job(next_job)[0]['can_apply'])

    def test_lighter_sets_require_confirmation_even_with_automatic_reduction_enabled(self):
        week = copy.deepcopy(self.program['days'])
        for i in (0, 4):
            week[i]['exercises'][0]['weight'] = 100
        before = svc.set_program('固定计划', '', week)
        cr.set_policy(True, True)
        sid, job = self.record_work_sets([(20, 8, None)] + [(80, 8, 9)] * 3)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 90
        report, _ = self.run_job(job, reply('adjust', plan, reviews=[vote()]))
        self.assertEqual(report['decision'], 'confirmation_required')
        self.assertTrue(report['can_apply'])
        self.assertIn('80kg', svc.get_report(sid)['content'])
        self.assertIn('下调', svc.get_report(sid)['content'])
        manual = cr.request_review()['latest']['id']
        review, _ = self.run_job(manual)
        self.assertEqual(review['changes'], report['changes'])
        self.assertTrue(review['can_apply'])
        self.assertEqual(svc.get_active_program(), before)
        cr.act(manual, 'apply')
        after = copy.deepcopy(before)
        for i in (0, 4):
            after['days'][i]['exercises'][0]['weight'] = 80
        self.assertEqual(svc.get_active_program(), after)
        self.assertIn('已按你确认', svc.get_report(sid)['content'])
        self.assertEqual(cr.view(job)['latest']['decision'], 'adjusted')
        cr.act(job, 'undo')
        self.assertEqual(svc.get_active_program(), before)

    def test_lower_threshold_needs_all_work_sets_and_positive_load(self):
        for weights, decision in [
                ([50, 50, 50], 'confirmation_required'),
                ([50.25, 50.25, 50.25], 'kept'),
                ([50, 50.25, 50], 'kept'),
                ([20, 60, 60, 60], 'kept'),
                ([60, 60, 40], 'kept'),
                ([0, 0, 0], 'kept'),
                ([40, 40], 'insufficient')]:
            with self.subTest(weights=weights):
                fresh_db()
                before = make_program()
                sid, job = self.record_work_sets([(w, 8, None) for w in weights])
                result, _ = self.run_job(job)
                self.assertEqual(result['decision'], decision)
                self.assertEqual(result['can_apply'], decision == 'confirmation_required')
                if result['can_apply']:
                    cr.act(job, 'discard')
                    self.assertIn('已忽略', svc.get_report(sid)['content'])
                if decision == 'insufficient':
                    self.assertIn('低于', svc.get_report(sid)['content'])
                    self.assertIn('低于', result['reason'])
                self.assertEqual(svc.get_active_program(), before)

    def test_lower_gap_respects_caution_reps_and_corrected_evidence(self):
        sid, job = self.record_work_sets([(40, 8, 9)] * 3)
        cautious, _ = self.run_job(job, reply('insufficient', reason='今天刻意减量，先保持。', reviews=[vote('insufficient')]))
        self.assertFalse(cautious['can_apply'])
        manual = cr.request_review()['latest']['id']
        self.assertTrue(self.run_job(manual)[0]['can_apply'])
        ex = svc.get_session(sid)['exercises'][0]
        svc.delete_set(ex['sets'][-1]['id'])
        svc.log_set(ex['id'], 40, 6, 9)
        facts.sync_session(sid)
        with self.assertRaises(svc.Conflict):
            cr.act(manual, 'apply')
        result, _ = self.run_job(cr.request_review()['latest']['id'])
        self.assertFalse(result['can_apply'])
        self.assertIn('目标次数', result['reason'])
        self.assertEqual(svc.get_active_program(), self.program)

    def test_lower_gap_uses_adopted_load_and_restores_it_on_undo(self):
        self.train()
        self.train('2026-10-30')
        _, job = self.record_work_sets([(51.5, 8, 8)] * 3, day='2026-11-02')
        result, _ = self.run_job(job)
        self.assertTrue(result['can_apply'])
        with on('2026-11-03'):
            cr.act(job, 'apply')
            self.assertEqual(svc.get_day_plan('2026-11-06')['day']['exercises'][0]['weight'], 51.5)
            cr.act(job, 'undo')
            self.assertEqual(svc.get_day_plan('2026-11-06')['day']['exercises'][0]['weight'], 61.5)

    def test_manual_review_can_confirm_both_directions_together(self):
        self.record_work_sets([(70, 8, None)] * 3)
        self.record_work_sets([(70, 5, 9)] * 3, day='2026-10-28')
        job = cr.request_review()['latest']['id']
        result, _ = self.run_job(job)
        self.assertTrue(result['can_apply'])
        self.assertEqual(len(result['changes']), 3)
        self.assertEqual(svc.get_active_program(), self.program)
        cr.act(job, 'apply')
        expected = copy.deepcopy(self.program)
        for i in (0, 2, 4):
            expected['days'][i]['exercises'][0]['weight'] = 70
        self.assertEqual(svc.get_active_program(), expected)
        cr.act(job, 'undo')
        self.assertEqual(svc.get_active_program(), self.program)

    def test_manual_review_uses_latest_matching_work_even_after_another_training_day(self):
        svc.reset('profile')  # 未设置器材不等于明确没有器材
        cr.set_policy(False, False)
        self.record_work_sets([(20, 8, None)] + [(80, 8, None)] * 3)
        self.record_work_sets([(80, 5, 8)] * 3, day='2026-10-28')
        job = cr.request_review()['latest']['id']
        result, _ = self.run_job(job)
        self.assertTrue(result['can_apply'], result['reason'])
        self.assertIn('80kg', result['reason'])
        self.assertIn('2026-10-26', result['reason'])
        cr.act(job, 'apply')
        expected = copy.deepcopy(self.program)
        for index in (0, 4):
            expected['days'][index]['exercises'][0]['weight'] = 80
        self.assertEqual(svc.get_active_program(), expected)
        cr.act(job, 'undo')
        self.assertEqual(svc.get_active_program(), self.program)

    def test_manual_confirmation_and_undo_update_report_and_preserve_prior_progression(self):
        self.train()
        sid, job = self.record_work_sets([(80, 8, 7)] * 3, day='2026-10-30')
        result, _ = self.run_job(job)
        self.assertTrue(result['can_apply'])
        manual = cr.request_review()['latest']['id']
        self.run_job(manual)
        with on('2026-10-31'):
            def future():
                return svc.get_day_plan('2026-11-02')['day']['exercises'][0]['weight']
            self.assertEqual(future(), 61.5)
            cr.act(manual, 'apply')
            self.assertEqual(future(), 80)
            self.assertEqual(cr.view(job)['latest']['decision'], 'adjusted')
            self.assertIn('已按你确认', svc.get_report(sid)['content'])
            with self.assertRaises(svc.Conflict):
                cr.act(job, 'apply')
            cr.act(job, 'undo')
            self.assertEqual(future(), 61.5)
            self.assertIn('已撤销', svc.get_report(sid)['content'])
            replay, _ = self.run_job(cr.request_review()['latest']['id'])
            self.assertFalse(replay['can_apply'])
            self.assertEqual(future(), 61.5)

    def test_revised_sources_do_not_resurrect_an_invalid_target_on_undo(self):
        self.train()
        sid, job = self.record_work_sets([(80, 8, 7)] * 3, day='2026-10-30')
        self.run_job(job)
        cr.act(job, 'apply')
        svc.delete_set(svc.get_session(sid)['exercises'][0]['sets'][0]['id'])
        facts.sync_session(sid)
        cr.act(job, 'undo')
        with on('2026-10-31'):
            self.assertEqual(svc.get_day_plan('2026-11-02')['day']['exercises'][0]['weight'], 60)

    def test_high_single_incomplete_or_strained_sets_are_explained_without_a_raise(self):
        for sets, reason in [
                ([(80, 8, None)], '目标次数'),
                ([(60, 8, 7), (100, 8, 6), (60, 8, 7)], '个别'),
                ([(80, 8, 7), (80, 8, 6), (80, 7, 7)], '目标次数'),
                ([(80, 8, 9)] * 3, '用力程度')]:
            with self.subTest(reason=reason):
                fresh_db()
                self.program = make_program()
                sid, job = self.record_work_sets(sets)
                result, _ = self.run_job(job)
                self.assertEqual(result['decision'], 'insufficient')
                self.assertFalse(result['can_apply'])
                self.assertIn(reason, svc.get_report(sid)['content'])
                self.assertEqual(svc.get_active_program(), self.program)

    def test_no_recommendation_from_one_off_edited_stale_or_superseded_evidence(self):
        for mode in ('edited', 'custom', 'new-program', 'more-recent', 'ordinary'):
            with self.subTest(mode=mode):
                fresh_db()
                make_program()
                if mode == 'custom':
                    svc.save_day_plan('2026-10-26', self.program['days'][0])
                weight = 69.75 if mode == 'ordinary' else 80
                self.record_work_sets([(weight, 8, None)] * 3, edit=mode == 'edited')
                if mode == 'new-program':
                    make_program()
                if mode == 'more-recent':
                    self.train('2026-10-30')
                result, _ = self.run_job(cr.request_review()['latest']['id'])
                self.assertEqual(result['decision'], 'kept')

    def test_unmapped_lift_and_unverified_replacement_are_not_silently_accepted(self):
        svc.reset('profile')
        week = copy.deepcopy(self.program['days'])
        week[0]['exercises'][0]['name'] = '自定义胸推'
        saved = svc.set_program('固定计划', '', week)
        _, job = self.record_work_sets([(80, 8, 7)] * 3)
        result, _ = self.run_job(job)
        self.assertFalse(result['can_apply'])
        self.assertIn('自定义胸推', result['reason'])
        self.assertIn('手动修改', result['reason'])
        self.assertEqual(svc.get_active_program(), saved)
        plan = candidate()
        plan['days'][0]['exercises'][0].update(name='哑铃卧推', catalog_id='dumbbell_bench')
        with self.assertRaisesRegex(ValueError, '不可用器材'):
            rules.validate(json.loads(self.row(job)['snapshot']), rules.Plan.model_validate(plan))

        self.record_work_sets([(100, 5, 8)] * 3, day='2026-10-28')
        manual = cr.request_review()['latest']['id']
        mixed, _ = self.run_job(manual)
        self.assertTrue(mixed['can_apply'], mixed['reason'])
        self.assertIn('手动修改', mixed['reason'])
        cr.act(manual, 'apply')
        after = svc.get_active_program()
        self.assertEqual(after['days'][0], saved['days'][0])
        self.assertEqual(after['days'][2]['exercises'][0]['weight'], 100)

    def test_load_review_respects_conflicts_corrections_and_explicit_caution(self):
        sid, job = self.record_work_sets([(80, 8, None)] * 3)
        cautious, _ = self.run_job(job, reply('insufficient', reason='你说需要减量，先保持。', reviews=[vote('insufficient')]))
        self.assertFalse(cautious['can_apply'])
        job = cr.request_review()['latest']['id']
        pending, _ = self.run_job(job)
        self.assertTrue(pending['can_apply'])
        svc.delete_set(svc.get_session(sid)['exercises'][0]['sets'][0]['id'])
        self.assertFalse(cr.view(job)['latest']['can_apply'])
        with self.assertRaises(svc.Conflict):
            cr.act(job, 'apply')
        svc.set_equipment([])
        result, _ = self.run_job(cr.request_review()['latest']['id'])
        self.assertEqual(result['decision'], 'confirmation_required')
        self.assertIn('换成', result['reason'])
        fitted = json.loads(self.row(result['id'])['result'])['candidate']
        self.assertFalse(rules.conflicts(fitted, []))
        self.assertNotIn('杠铃卧推', json.dumps(fitted, ensure_ascii=False))
        self.assertEqual(svc.get_active_program(), self.program)

    def test_default_requires_confirmation_and_exact_apply_then_undo(self):
        session, job_id = self.train(rpe=9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        before = copy.deepcopy(svc.get_active_program())
        result, _ = self.run_job(job_id, reply('adjust', plan))
        self.assertEqual(result['decision'], 'confirmation_required')
        self.assertEqual(svc.get_active_program(), before)
        self.assertNotIn('已调整下次安排', svc.get_report(session['id'])['content'])
        out = cr.act(job_id, 'apply')['latest']
        self.assertEqual(out['decision'], 'adjusted')
        self.assertTrue(out['can_undo'])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 57)
        self.assertEqual(svc.get_session(session['id'])['exercises'][0]['target_weight'], 60)
        with self.assertRaises(svc.Conflict):
            cr.act(job_id, 'apply')
        self.assertEqual(cr.act(job_id, 'undo')['latest']['decision'], 'undone')
        self.assertEqual(svc.get_active_program(), before)

    def test_opted_in_small_supported_reduction_is_automatic_and_keeps_active_snapshot(self):
        cr.set_policy(True, True)
        _, first = self.train(rpe=9)
        with on('2026-10-30'):
            active = ai.plan_today()
        original_active = copy.deepcopy(svc.get_session(active['id']))
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        result, _ = self.run_job(first, reply('adjust', plan))
        self.assertEqual(result['decision'], 'adjusted')
        self.assertEqual(svc.get_session(active['id']), original_active)
        with on('2026-11-02'):
            future = ai.plan_today()
        self.assertEqual(future['exercises'][0]['target_weight'], 57)

    def test_model_cannot_add_another_raise_automatically(self):
        cr.set_policy(True, True)
        _, job_id = self.train(rpe=7)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 65.0
        out, _ = self.run_job(job_id, reply('adjust', plan))
        self.assertEqual(out['decision'], 'confirmation_required')
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 60)

    def test_unrelated_profile_edit_cannot_reuse_fatigue_for_another_auto_reduction(self):
        cr.set_policy(True, True)
        _, job_id = self.train(rpe=9)
        plan = candidate(); plan['days'][0]['exercises'][0]['weight'] = 57.0
        self.run_job(job_id, reply('adjust', plan))
        svc.update_profile({'age': '30'})
        next_job = cr.view()['latest']['id']
        plan = candidate(); plan['days'][0]['exercises'][0]['weight'] = 54.0
        result, _ = self.run_job(next_job, reply('adjust', plan))
        self.assertEqual(result['decision'], 'confirmation_required')
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 57)

    def test_regeneration_shares_the_original_receipt_and_does_not_compound(self):
        cr.set_policy(True, True)
        session, job_id = self.train(rpe=9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        self.run_job(job_id, reply('adjust', plan))
        second = candidate()
        second['days'][0]['exercises'][0]['weight'] = 54.0
        with mock.patch.object(ai, '_complete', Script(reply('adjust', second))):
            cr.generate_report(session['id'], force=True)
        latest_id = svc.get_report(session['id'])['coach_job_id']
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 57)
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM coach_plan_version').fetchone()[0], 1)
        self.assertTrue(cr.view(latest_id)['latest']['can_undo'])
        cr.act(latest_id, 'undo')
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 60)
        self.assertEqual(cr.view(job_id)['latest']['decision'], 'undone')
        self.assertIn('已撤销', svc.get_report(session['id'])['details'])
        self.assertNotIn('已撤销', svc.get_report(session['id'])['content'])

    def test_declared_big_change_and_unsupported_reduction_stay_pending(self):
        cr.set_policy(True, True)
        _, job_id = self.train(rpe=7)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        out, _ = self.run_job(job_id, reply('adjust', plan))
        self.assertEqual(out['decision'], 'confirmation_required')

    def test_equipment_removal_is_durable_and_known_conflicts_are_visible(self):
        svc.set_equipment([i for i in equipment.BY_ID if i != 'barbell'])
        out = cr.view()
        self.assertEqual(out['latest']['trigger'], 'equipment')
        self.assertTrue(any('杠铃卧推' in c for c in out['conflicts']))
        with db.connect() as conn:
            snap = json.loads(conn.execute('SELECT snapshot FROM coach_job WHERE id=?', (out['latest']['id'],)).fetchone()[0])
        self.assertNotIn('barbell', snap['equipment'])
        self.assertEqual(snap['last_equipment_edit']['removed'], ['barbell'])
        self.assertFalse(snap['last_equipment_edit']['added'])

    def test_keep_with_unusable_gear_offers_a_real_week_without_touching_a_date(self):
        svc.save_day_plan('2026-10-30', self.program['days'][3])
        svc.update_profile({'equipment': '回家了，只有哑铃和弹力带'})
        job = cr.view()['latest']
        self.assertEqual(job['trigger'], 'equipment')
        result, script = self.run_job(job['id'], reply('keep'))
        payload = json.loads(script.calls[0]['input'][1]['content'])
        self.assertIn('dumbbell', payload['equipment'])
        self.assertNotIn('barbell', payload['equipment'])
        self.assertTrue(payload['equipment_conflicts'])
        self.assertEqual(result['decision'], 'confirmation_required')
        self.assertEqual(svc.get_active_program(), self.program)
        self.assertIn('哑铃地板卧推', result['reason'])
        cr.act(job['id'], 'apply')
        self.assertFalse(cr.view()['conflicts'])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 0)
        self.assertEqual(svc.get_day_plan('2026-10-30')['day']['type'], 'rest')

    def test_short_feedback_keeps_one_observation_and_one_tip(self):
        session, job_id = self.train()
        self.run_job(job_id, reply(summary='**本次情况**\n卧推最后一组也做满了。多余的第二句。',
                                   attention='下次放慢一点。还有一点。', reason='长篇依据' * 50))
        content = svc.get_report(session['id'])['content']
        self.assertIn('下次放慢一点。', content)
        self.assertNotIn('多余的第二句', content)
        self.assertNotIn('还有余力', content)
        snap = json.loads(self.row(job_id)['snapshot'])['session']
        text = cr.short_feedback(snap, {'summary': '总体来说' * 40, 'attention': '下次加重到90kg。'}, [])
        self.assertEqual(len(text.splitlines()), 2)
        self.assertLessEqual(len(text), 64)
        self.assertNotIn('总体', text)
        self.assertNotIn('90', text)
        snap['exercises'][0]['sets'] = []
        self.assertIn('没记组次', cr.short_feedback(snap, {}, []))

    def test_judgment_has_to_match_the_logged_effort_not_just_name_the_moves(self):
        _, job_id = self.train(rpe=9)
        session = json.loads(self.row(job_id)["snapshot"])["session"]
        for summary in ("今天练了杠铃卧推和拉伸。", "杠铃卧推完成3组。", "杠铃卧推还有余力。", "很棒，继续加油！"):
            text = cr.short_feedback(session, dict(summary=summary, attention="下次试试加重。"), ["杠铃卧推下次 62kg"])
            self.assertIn("吃力", text)
            self.assertNotIn("62", text)
            self.assertNotIn("加重", text)
        good = dict(summary="杠铃卧推最后挺吃力，今天就够了。", attention="下次组间多歇一会。")
        self.assertEqual(cr.short_feedback(session, good, []), good["summary"] + "\n" + good["attention"])

    def test_like_for_like_progress_drop_and_sparse_records(self):
        _, job_id = self.train(rpe=8)
        session = json.loads(self.row(job_id)["snapshot"])["session"]
        previous = json.loads(json.dumps(session))
        previous.update(id=1234, date="2026-10-19")
        previous["exercises"][0]["sets"][2]["reps"] = 7
        self.assertIn("进步", cr.short_feedback(session, {}, [], [session, previous]))
        self.assertNotIn("进步", cr.short_feedback(session, {}, [], [dict(previous, date="2026-10-27")]))
        previous["exercises"][0]["sets"][0]["weight"] = 50
        self.assertNotIn("进步", cr.short_feedback(session, {}, [], [previous]))
        ex = session["exercises"][0]
        ex["sets"][-1]["reps"] = 5
        self.assertIn("后劲", cr.short_feedback(session, {}, []))
        ex["sets"][-1]["weight"] = 70
        self.assertNotIn("后劲", cr.short_feedback(session, {}, []))
        ex["sets"] = []
        session["exercises"][-1]["sets"] = [dict(reps=2, weight=0)]
        self.assertIn("判断不了", cr.short_feedback(session, {}, []))

    def test_explicitly_empty_and_unspecified_gear_are_distinct(self):
        svc.set_equipment([])
        self.assertEqual(svc.current_equipment(), [])
        self.assertTrue(cr.view()['conflicts'])
        svc.reset('profile')
        self.assertIsNone(svc.current_equipment())
        self.assertEqual(svc.equipment_change(), {})
        self.assertFalse(cr.view()['conflicts'])

    def test_available_equivalent_replacement_applies_without_transferring_weight(self):
        days = copy.deepcopy(self.program['days'])
        for day in days:
            if not any(e['name'] == '杠铃卧推' for e in day['exercises']):
                day.update(type='rest', exercises=[])
        svc.set_program(self.program['name'], self.program['description'], days)
        cr.set_policy(True, True)
        svc.set_equipment([i for i in equipment.BY_ID if i != 'barbell'])
        job_id = cr.view()['latest']['id']
        plan = candidate()
        for day in plan['days']:
            for ex in day['exercises']:
                if ex['name'] == '杠铃卧推':
                    ex.update(name='俯卧撑', catalog_id='pushup', weight=0.0)
        out, _ = self.run_job(job_id, reply('adjust', plan))
        self.assertEqual(out['decision'], 'adjusted')
        self.assertFalse(cr.view()['conflicts'])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 0)

    def test_new_movement_without_own_weight_evidence_needs_confirmation(self):
        cr.set_policy(True, True)
        _, job_id = self.train()
        plan = candidate()
        plan['days'][0]['exercises'][0].update(name='哑铃卧推', catalog_id='dumbbell_bench', weight=20.0)
        out, _ = self.run_job(job_id, reply('adjust', plan))
        self.assertEqual(out['decision'], 'confirmation_required')

    def test_changed_input_supersedes_inflight_result_and_queues_latest(self):
        _, job_id = self.train(rpe=9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        before = template_hash()
        def changing(_snapshot):
            svc.update_profile({'session_minutes': '45'})
            return rules.Analysis.model_validate(dict(summary='复核', attention='注意完成情况', decision='adjust', reason='合成依据', plan=plan))
        with mock.patch.object(cr, 'analyze', changing):
            cr.run_one(job_id, include_delayed=True)
        self.assertEqual(self.row(job_id)['status'], 'superseded')
        self.assertEqual(template_hash(), before)
        with db.connect() as conn:
            latest = conn.execute("SELECT * FROM coach_job WHERE kind='report' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertNotEqual(latest['id'], job_id)
        self.assertEqual(json.loads(latest['snapshot'])['profile']['session_minutes'], '45')

    def test_concurrent_manual_plan_edit_prevents_candidate_apply(self):
        _, job_id = self.train(rpe=9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        self.run_job(job_id, reply('adjust', plan))
        day = copy.deepcopy(svc.get_active_program()['days'][0])
        day['name'] = '用户刚修改的名称'
        svc.update_program_day(0, day)
        with self.assertRaises(svc.Conflict):
            cr.act(job_id, 'apply')
        self.assertEqual(svc.get_active_program()['days'][0]['name'], day['name'])

    def test_discard_never_changes_plan_or_claims_a_write(self):
        _, job_id = self.train()
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 65.0
        before = template_hash()
        self.run_job(job_id, reply('confirm', plan))
        out = cr.act(job_id, 'discard')['latest']
        self.assertEqual(out['decision'], 'discarded')
        self.assertEqual(template_hash(), before)
        self.assertFalse(out['can_apply'])

    def test_repeated_same_scope_changes_coalesce_and_noop_deduplicates(self):
        for weight in ('70', '71', '72', '72'):
            svc.update_profile({'weight_kg': weight})
        with db.connect() as conn:
            pending = conn.execute("SELECT * FROM coach_job WHERE kind='plan' AND status='queued'").fetchall()
        self.assertEqual(len(pending), 1)
        self.assertEqual(json.loads(pending[0]['snapshot'])['profile']['weight_kg'], '72')

    def test_reverting_profile_to_an_earlier_queued_input_revives_the_right_job(self):
        svc.update_profile({'age': '30'}); first = cr.view()['latest']['id']
        svc.update_profile({'age': '31'}); second = cr.view()['latest']['id']
        svc.update_profile({'age': '30'})
        self.assertEqual(cr.view()['latest']['id'], first)
        self.assertEqual(self.row(first)['status'], 'queued')
        self.assertEqual(self.row(second)['status'], 'superseded')
        result, _ = self.run_job(first)
        self.assertEqual(result['status'], 'ready')

    def test_reverting_a_set_correction_restores_the_cached_ready_report(self):
        session, job_id = self.train()
        self.run_job(job_id)
        ex_id = svc.get_session(session['id'])['exercises'][0]['id']
        with on('2026-10-26', 12):
            changed = svc.log_set(ex_id, 60, 8, 7)
            extra = changed['exercises'][0]['sets'][-1]['id']
            self.assertEqual(svc.get_report(session['id'])['status'], 'pending')
            svc.delete_set(extra)
        report = svc.get_report(session['id'])
        self.assertEqual((report['status'], report['coach_job_id']), ('ready', job_id))
        self.assertEqual(cr.view()['latest']['id'], job_id)
        self.assertIn('保持当前计划', report['details'])
        self.assertNotIn('计划复核', report['content'])

    def test_reverting_to_inflight_report_restores_its_pointer_before_result_arrives(self):
        session, job_id = self.train()
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET status='running',claim_token='inflight',lease_until=? WHERE id=?", (time.time()+100, job_id))
        old = self.row(job_id)
        ex_id = svc.get_session(session['id'])['exercises'][0]['id']
        with on('2026-10-26', 12):
            changed = svc.log_set(ex_id, 60, 8, 7)
            svc.delete_set(changed['exercises'][0]['sets'][-1]['id'])
        self.assertEqual(svc.get_report(session['id'])['coach_job_id'], job_id)
        analysis = rules.Analysis.model_validate(dict(summary='完成复核', attention='无', decision='keep', reason='保持当前安排', plan=None))
        self.assertTrue(cr._complete(old, 'inflight', analysis))
        self.assertEqual(svc.get_report(session['id'])['status'], 'ready')

    def test_expired_lease_can_resume_and_old_token_cannot_write(self):
        _, job_id = self.train()
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET status='running',attempts=1,lease_until=?,claim_token='old' WHERE id=?", (time.time()-1, job_id))
        self.run_job(job_id)
        self.assertEqual((self.row(job_id)['status'], self.row(job_id)['attempts']), ('ready', 2))
        fake = rules.Analysis.model_validate(dict(summary='旧工作进程', attention='无', decision='keep', reason='无', plan=None))
        self.assertFalse(cr._complete(self.row(job_id), 'old', fake))
        self.assertNotIn('旧工作进程', svc.get_report(self.row(job_id)['source_id'])['content'])

    def test_retry_exhaustion_and_expired_last_attempt_are_not_permanent_pending(self):
        session, job_id = self.train()
        with mock.patch.object(ai, '_complete', side_effect=RuntimeError('synthetic-sensitive-error')):
            with self.assertLogs('app.coach_review', level='WARNING') as logs:
                for _ in range(cr.MAX_ATTEMPTS):
                    cr.run_one(job_id, include_delayed=True)
        self.assertNotIn('synthetic-sensitive-error', str(logs.output))
        self.assertEqual(self.row(job_id)['status'], 'failed')
        self.assertEqual(svc.get_report(session['id'])['status'], 'failed')
        self.assertFalse(cr.run_one(job_id, include_delayed=True))
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET status='running',lease_until=?,attempts=? WHERE id=?", (time.time()-1, cr.MAX_ATTEMPTS, job_id))
            conn.execute("UPDATE session_report SET status='pending' WHERE session_id=?", (session['id'],))
        cr.run_one(job_id, include_delayed=True)
        self.assertEqual(svc.get_report(session['id'])['status'], 'failed')
        self.assertTrue(svc.get_session(session['id'])['exercises'][0]['sets'])

    def test_failed_apply_rolls_back_plan_and_receipt_together(self):
        _, job_id = self.train(rpe=9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        self.run_job(job_id, reply('adjust', plan))
        before = template_hash()
        with db.connect() as conn:
            conn.execute("CREATE TRIGGER reject_receipt BEFORE INSERT ON coach_plan_version BEGIN SELECT RAISE(ABORT,'synthetic rollback'); END")
        with self.assertRaises(Exception):
            cr.act(job_id, 'apply')
        self.assertEqual(template_hash(), before)
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM coach_plan_version').fetchone()[0], 0)

    def test_unknown_or_unavailable_new_exercise_and_time_limits_are_rejected(self):
        _, job_id = self.train()
        with db.connect() as conn:
            snapshot = json.loads(conn.execute('SELECT snapshot FROM coach_job WHERE id=?', (job_id,)).fetchone()[0])
        for field, value in [('catalog_id', 'invented'), ('name', '未映射的新动作')]:
            plan = candidate()
            plan['days'][0]['exercises'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                rules.validate(snapshot, rules.Plan.model_validate(plan))

        plan = candidate()
        without_gear = copy.deepcopy(snapshot)
        without_gear['equipment'] = []
        with self.assertRaises(ValueError):
            rules.validate(without_gear, rules.Plan.model_validate(plan))
        snapshot['profile']['session_minutes'] = '1'
        with self.assertRaises(ValueError):
            rules.validate(snapshot, rules.Plan.model_validate(plan))
        snapshot['profile'] = {'days_per_week': '1'}
        with self.assertRaises(ValueError):
            rules.validate(snapshot, rules.Plan.model_validate(plan))
        for person in [{'days_per_week': '0'}, {'session_minutes': '0'}, {'session_minutes': '-30'}, {'days_per_week': '暂时不确定'}]:
            snapshot['profile'] = person
            with self.subTest(profile=person), self.assertRaises(ValueError):
                rules.validate(snapshot, rules.Plan.model_validate(plan))

    def test_confirmation_diff_includes_rest_notes_focus_and_both_prescriptions(self):
        _, job_id = self.train(rpe=9)
        snapshot = json.loads(self.row(job_id)['snapshot'])
        plan = candidate()
        plan['days'][0]['exercises'][0].update(rest_sec=240, notes='合成动作说明')
        plan['days'][0]['focus'] = '合成新重点'
        checked, changes = rules.validate(snapshot, rules.Plan.model_validate(plan))
        diff = '\n'.join(changes)
        for expected in ('原安排：', '建议安排：', '240秒', '合成动作说明', '合成新重点', '90秒'):
            self.assertIn(expected, diff)
        self.assertFalse(rules.automatic(snapshot, checked))

    def test_large_rest_extension_and_instruction_changes_require_confirmation(self):
        _, job_id = self.train(rpe=9)
        snapshot = json.loads(self.row(job_id)['snapshot'])
        for extra, expected in ((30, True), (31, False)):
            plan = candidate()
            plan['days'][0]['exercises'][0]['rest_sec'] += extra
            self.assertEqual(rules.automatic(snapshot, plan), expected)
        plan = candidate()
        plan['days'][0]['exercises'][0]['notes'] = '合成的新说明，须确认'
        self.assertFalse(rules.automatic(snapshot, plan))
        plan = candidate(); plan['days'][0]['focus'] = '合成新重点'
        self.assertFalse(rules.automatic(snapshot, plan))

    def test_no_plan_and_insufficient_data_have_no_mutating_effect(self):
        session, job_id = self.train()
        before = template_hash()
        result, _ = self.run_job(job_id, reply('insufficient', reason='缺少本次疲劳原因，先保持。'))
        self.assertEqual(result['decision'], 'insufficient')
        self.assertEqual(template_hash(), before)
        self.assertNotIn('已调整', svc.get_report(session['id'])['content'])

    def test_weekly_tick_is_once_per_business_week_without_any_app_request(self):
        with on('2026-10-26'):
            first = cr.weekly_tick()
            self.assertIsNotNone(first)
            self.assertIsNone(cr.weekly_tick())
        with on('2026-11-02'):
            self.assertIsNotNone(cr.weekly_tick())
        cr.set_policy(False, False)
        with on('2026-11-09'):
            self.assertIsNone(cr.weekly_tick())

    def test_new_business_week_can_retry_a_previously_exhausted_plan_check(self):
        with on('2026-10-26'):
            job_id = cr.weekly_tick()
            with mock.patch.object(ai, '_complete', side_effect=RuntimeError('synthetic offline')):
                for _ in range(cr.MAX_ATTEMPTS):
                    cr.run_one(job_id, include_delayed=True)
            self.assertEqual(self.row(job_id)['status'], 'failed')
        with on('2026-11-02'):
            self.assertEqual(cr.weekly_tick(), job_id)
            self.assertEqual((self.row(job_id)['status'], self.row(job_id)['attempts'], self.row(job_id)['manual']), ('queued', 0, 0))

    def test_auto_daily_cap_does_not_silently_leave_report_pending(self):
        session, job_id = self.train()
        with mock.patch.object(cr, 'AUTO_DAILY_LIMIT', 0), mock.patch.object(cr, 'analyze') as model:
            cr.run_one(job_id, include_delayed=True)
        self.assertFalse(model.called)
        self.assertEqual(self.row(job_id)['status'], 'failed')
        self.assertEqual(svc.get_report(session['id'])['status'], 'failed')

    def test_global_ai_quota_exhaustion_is_not_retried_in_a_loop(self):
        session, job_id = self.train()
        with mock.patch.object(ai, '_complete', side_effect=ai.QuotaExceeded('synthetic quota')) as model:
            cr.run_one(job_id, include_delayed=True)
            self.assertFalse(cr.run_one(job_id, include_delayed=True))
        self.assertEqual(model.call_count, 1)
        self.assertEqual(self.row(job_id)['status'], 'failed')
        self.assertIn('额度', self.row(job_id)['error'])
        self.assertEqual(svc.get_report(session['id'])['status'], 'failed')

    def test_reset_removes_review_snapshots_and_prevents_late_apply(self):
        _, job_id = self.train()
        old = self.row(job_id)
        svc.reset('sessions')
        self.assertEqual(cr.view()['latest'], None)
        analysis = rules.Analysis.model_validate(dict(summary='无', attention='无', decision='keep', reason='无', plan=None))
        self.assertFalse(cr._complete(old, 'any-old-token', analysis))

    def test_deleted_session_disappears_from_snapshots_and_its_target_is_revoked(self):
        first, old_job = self.train('2026-10-26')
        second, _ = self.train('2026-10-30')
        svc.delete_session(first['id'])
        with db.connect() as conn:
            for row in conn.execute('SELECT source_id,snapshot FROM coach_job'):
                snapshot = json.loads(row['snapshot'])
                self.assertNotEqual(row['source_id'], first['id'])
                self.assertNotIn(first['id'], [s['id'] for s in snapshot['recent']])
            self.assertFalse(conn.execute("SELECT 1 FROM next_target WHERE status='active'").fetchone())
            self.assertFalse(conn.execute('SELECT 1 FROM coach_job WHERE id=?', (old_job,)).fetchone())
        self.assertEqual(len(svc.get_session(second['id'])['exercises'][0]['sets']), 3)

    def test_completion_claims_are_not_forwarded_as_saved_plan(self):
        session, job_id = self.train()
        self.run_job(job_id, reply(summary='已修改周计划。', reason='已更新目标重量。'))
        content = svc.get_report(session['id'])['content']
        self.assertNotIn('已修改周计划', content)
        self.assertNotIn('已更新目标重量', content)
        self.assertEqual(svc.get_report(session['id'])['status'], 'pending')
        self.assertIsNone(cr.view(job_id)['latest']['ai_review'])
        self.assertNotIn('已更新目标重量', svc.get_report(session['id'])['details'])

    def test_missing_personal_api_fails_once_without_provider_or_auto_quota(self):
        session, job_id = self.train()
        saved = ai_config.current(); ai_config.delete()
        with mock.patch.object(ai_protocol, 'complete') as provider:
            self.assertTrue(cr.run_one(job_id, include_delayed=True))
        provider.assert_not_called()
        row = self.row(job_id)
        self.assertEqual(row['status'], 'failed'); self.assertEqual(row['attempts'], 1)
        self.assertIn('AI 设置', row['error'])
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM coach_usage').fetchone()[0], 0)
        self.assertEqual(svc.get_report(session['id'])['status'], 'failed')
        ai_config.save(saved)

    def test_transient_personal_provider_failure_keeps_existing_retry_policy(self):
        session, job_id = self.train()
        error = ai_config.AIConfigError('合成网络暂不可用', 'ai_connection_failed', 502)
        with mock.patch.object(ai_protocol, 'complete', side_effect=error):
            self.assertTrue(cr.run_one(job_id, include_delayed=True))
        row = self.row(job_id)
        self.assertEqual(row['status'], 'queued'); self.assertEqual(row['attempts'], 1)
        self.assertEqual(svc.get_report(session['id'])['status'], 'pending')

    def test_idle_sweep_does_not_take_a_write_lock_or_reserve_a_background_slot(self):
        from app import ai_dispatcher
        worker = cr.Worker(lambda path: None)
        svc.set_setting('coach_last_week', cr.dumps(list(clock.today().isocalendar()[:2])))
        with mock.patch.object(worker, 'paths', return_value=[Path(db.current_path())]), \
                mock.patch.object(db, 'write_lock') as lock, \
                mock.patch.object(ai_dispatcher.dispatcher, 'submit') as submit:
            worker.tick()
        lock.assert_not_called()
        submit.assert_not_called()

    def test_sweep_eligibility_includes_expired_leases_and_delayed_retries(self):
        _, job_id = self.train()
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET available_at=? WHERE id=?", (time.time()+120, job_id))
        self.assertFalse(cr._scheduled_work()[2])
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET status='running',lease_until=0 WHERE id=?", (job_id,))
        self.assertTrue(cr._scheduled_work()[2])
        with db.connect() as conn:
            conn.execute("UPDATE coach_job SET status='failed' WHERE id=?", (job_id,))
        self.assertTrue(cr._scheduled_work()[2])

    def test_worker_provider_receives_each_registered_account_configuration(self):
        original = db.current_path(); paths = []; expected = []
        for number in range(2):
            path = TMP / ('provider-worker-' + str(time.time_ns()) + '.db')
            db.use(str(path)); db.init_db(); make_program()
            config = ai_config.Config('https://api.example.com/v1/', 'worker-model-' + str(number), 'responses', 'worker-personal-key-' + str(number))
            ai_config.save(config); svc.set_equipment(['barbell', 'flat_bench']); cr.request_review()
            paths.append(path); expected.append((config.model, config.api_key))
        db.use(original); observed = []
        def provider(config, messages, **kwargs):
            observed.append((config.model, config.api_key))
            return reply()
        worker = cr.Worker(lambda path: db.init_db())
        with mock.patch.object(worker, 'paths', return_value=paths), mock.patch.object(cr, 'weekly_tick'), mock.patch.object(ai_protocol, 'complete', side_effect=provider), mock.patch.object(cr.time, 'time', return_value=time.time() + 10):
            worker.tick()
        self.assertEqual(observed, expected)
        self.assertEqual(db.current_path(), original)

    def test_worker_runs_registered_scopes_with_timezone_and_restores_context(self):
        original = db._current.get()
        paths = []
        for number, zone in enumerate(('Asia/Shanghai', 'America/New_York')):
            path = TMP / f'worker-{time.time_ns()}-{number}.db'
            db.use(str(path)); db.init_db(); make_program()
            ai_config.save(ai_config.Config('https://api.example.com/v1/', 'worker-model-' + str(number), 'responses', 'worker-synthetic-key-' + str(number)))
            svc.set_setting('timezone', zone)
            svc.set_equipment(['barbell', 'flat_bench'])
            paths.append(path)
        db.use(original)
        observations = []
        def inspect(snapshot):
            observations.append((db._current.get(), clock.zone().key))
            return rules.Analysis.model_validate(dict(summary='已复核', attention='无', decision='keep', reason='保持', plan=None))
        worker = cr.Worker(lambda path: db.init_db())
        future = time.time() + 10
        with mock.patch.object(worker, 'paths', return_value=[*paths, TMP / 'missing-worker.db']), mock.patch.object(cr, 'analyze', inspect), mock.patch.object(cr.time, 'time', return_value=future):
            worker.tick()
        self.assertEqual(observations, [(str(paths[0]), 'Asia/Shanghai'), (str(paths[1]), 'America/New_York')])
        self.assertEqual(db._current.get(), original)
        self.assertFalse((TMP / 'missing-worker.db').exists())

    def test_worker_discovery_rejects_unregistered_names_and_symlink_escape(self):
        from app import users
        folder = TMP / f'worker-paths-{time.time_ns()}'
        folder.mkdir()
        outside = TMP / f'worker-outside-{time.time_ns()}.db'
        outside.touch()
        (folder / 'escape.db').symlink_to(outside)
        worker = cr.Worker(lambda path: None)
        with mock.patch.object(users, 'USERS_DIR', folder), mock.patch.object(users, 'load', return_value={'valid': {}, '../escape': {}, 'escape': {}}):
            paths = list(worker.paths())
        self.assertIn(folder / 'valid.db', paths)
        self.assertNotIn(folder / 'escape.db', paths)
        self.assertEqual(len(paths), 2)  # owner + one registered normal path

    def test_disabled_daemon_and_explicit_tick_are_separate(self):
        worker = cr.Worker(lambda path: None)
        with mock.patch.dict(cr.os.environ, {'EVOLVE_COACH_WORKER_ENABLED': '0'}):
            worker.start()
        self.assertIsNone(worker.thread)
        with mock.patch.dict(cr.os.environ, {'EVOLVE_COACH_WORKER_ENABLED': '1'}), mock.patch.object(worker, 'tick', side_effect=worker.stop_event.set) as tick:
            worker.start()
            worker.thread.join(timeout=2)
            self.assertTrue(tick.called)
            worker.stop()
        self.assertFalse(worker.thread.is_alive())

    def test_invalid_saved_timezone_falls_back_without_stranding_jobs(self):
        svc.set_setting('timezone', 'invalid/timezone')
        worker = cr.Worker(lambda path: None)
        future = time.time() + 10
        observations = []
        def inspect(snapshot):
            observations.append(clock.zone().key)
            return rules.Analysis.model_validate(dict(summary='复核', attention='无', decision='keep', reason='保持', plan=None))
        svc.update_profile({'weight_kg': '70'})
        with mock.patch.object(worker, 'paths', return_value=[Path(db._current.get())]), mock.patch.object(cr, 'analyze', inspect), mock.patch.object(cr.time, 'time', return_value=future):
            worker.tick()
        self.assertEqual(observations, [clock.DEFAULT_TZ])

    def test_worker_survives_discovery_error_and_resumes_without_restart(self):
        worker = cr.Worker(lambda path: None)
        attempts = []
        def tick():
            attempts.append(len(attempts) + 1)
            if len(attempts) == 1:
                raise ValueError('synthetic-private-registry-contents')
            worker.stop_event.set()
        with mock.patch.object(worker, 'tick', side_effect=tick), mock.patch.object(cr, 'POLL_SECONDS', 0):
            with self.assertLogs('app.coach_review', level='WARNING') as captured:
                worker.loop()
        self.assertEqual(attempts, [1, 2])
        self.assertNotIn('synthetic-private-registry-contents', str(captured.output))

    def test_manual_review_still_works_when_periodic_review_is_disabled(self):
        cr.set_policy(False, False)
        result = cr.request_review()['latest']
        self.assertIsNotNone(result)
        self.assertEqual(result['status'], 'queued')


class ReviewApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main, users
        from support import write_users_file
        self.users = users
        self.folder = TMP / f'api-review-{time.time_ns()}'
        self.folder.mkdir()
        self.patches = [mock.patch.object(users, 'USERS_FILE', write_users_file()),
                        mock.patch.object(users, 'USERS_DIR', self.folder), mock.patch.object(users, '_cache', (-1.0, {}))]
        original_bind = clock.bind
        self.business_day = '2026-10-26'
        self.patches.append(mock.patch.object(clock, 'bind', side_effect=lambda zone: original_bind(zone, clock.parse_instant(self.business_day + 'T10:00:00+08:00'))))
        for patch in self.patches:
            patch.start(); self.addCleanup(patch.stop)
        self.client = TestClient(main.app)
        original = db._current.get()
        db.use(users.db_path('alice')); db.init_db(); make_program(); svc.set_equipment(list(equipment.BY_ID))
        ai_config.save(ai_config.Config('https://api.example.com/v1/', 'api-review-model', 'responses', 'api-review-synthetic-key'))
        self.addCleanup(db.use, original)

    def call(self, method, path, user='alice', **kwargs):
        return self.client.request(method, '/api' + path,
                                   headers={'Authorization': 'Bearer token-' + user, 'X-Timezone': 'Asia/Shanghai'}, **kwargs)

    def test_settings_and_review_jobs_are_account_scoped(self):
        self.assertEqual(self.client.get('/api/coach/review').status_code, 401)
        mine = self.call('PUT', '/coach/review/settings', json={'enabled': True, 'auto_apply': True})
        self.assertEqual(mine.status_code, 200)
        self.assertTrue(mine.json()['auto_apply'])
        job_id = mine.json()['latest']['id']
        self.assertFalse(self.call('GET', '/coach/review', user='bob').json()['auto_apply'])
        self.assertEqual(self.call('GET', f'/coach/review/{job_id}', user='bob').status_code, 404)
        self.assertEqual(self.call('PUT', '/coach/review/settings', json={'enabled': 1, 'auto_apply': False}).status_code, 422)
        self.assertNotIn('snapshot', mine.text)
        self.assertNotIn('input_hash', mine.text)

    def test_review_uses_the_account_provider_and_never_recycles_a_failed_verdict(self):
        session = self.call('POST', '/today/start').json()
        ex = session['exercises'][0]
        for _ in range(3):
            self.call('POST', f"/exercises/{ex['id']}/sets", json={'weight': 60, 'reps': 8, 'rpe': 7})
        path = f"/sessions/{session['id']}"
        remark = '午休时间紧，这次不宜按末组余力加量。'
        create = mock.Mock(return_value=reply(summary=remark, attention='下次休息充分再比较。'))
        with mock.patch.object(ai, 'ensure_calories'), mock.patch.object(
                ai_protocol, 'create_client', return_value=FakeResponseClient(create)):
            self.call('POST', path + '/finish', json={'notes': '午休时间紧'})
            ready = self.call('GET', path + '/report').json()
            self.assertEqual(ready['status'], 'ready')
            self.assertIn(remark, ready['content'])
            self.assertIn('AI 复核', ready['content'])
            when = ready['review']['ai_review']['completed_at']
            self.assertIn(when[:16].replace('T', ' '), ready['details'])
            cached = self.call('POST', path + '/report').json()
            self.assertEqual(cached['review']['ai_review'], ready['review']['ai_review'])
            create.assert_called_once()
            sent = create.call_args.kwargs
            self.assertEqual(sent['model'], 'api-review-model')
            self.assertEqual(sent['tool_choice']['name'], 'review_training')
            logged = json.loads(sent['input'][1]['content'])['session']
            self.assertEqual(logged['notes'], '午休时间紧')
            self.assertEqual(len(logged['exercises'][0]['sets']), 3)
            create.side_effect = ConnectionError('synthetic-private-error')
            pending = self.call('POST', path + '/report', params={'force': True}).json()
            self.assertEqual(pending['status'], 'pending')
            self.assertNotIn(remark, str(pending))
            for _ in range(2):
                cr.run_one(ready['review']['id'], include_delayed=True)
            failed = self.call('GET', path + '/report').json()
            self.assertEqual(failed['status'], 'failed')
            self.assertIsNone(failed['review']['ai_review'])
            self.assertIn('AI 复核未完成', failed['content'])
            self.assertNotIn('synthetic-private-error', str(failed))
            self.assertNotIn('还有余力', str(failed))
            self.assertNotIn(remark, str(failed))
            self.assertFalse(failed['details'])
            self.assertEqual(self.call('GET', path).json()['status'], 'done')
            create.side_effect = None
            self.call('POST', path + '/report', params={'force': True})
            self.assertIn(remark, self.call('GET', path + '/report').json()['content'])

    def test_working_load_confirmation_updates_fixed_plan_and_next_week_only(self):
        self.check_working_load(5, 30)

    def test_lighter_load_confirmation_updates_fixed_plan_and_next_week_only(self):
        self.check_working_load(100, 80)

    def check_working_load(self, target, actual):
        week = svc.get_active_program()['days']
        for i in (0, 4):
            week[i]['exercises'][0].update(weight=target, reps='8-10')
        week[2]['exercises'].append(dict(week[0]['exercises'][0], reps='12'))
        before = svc.set_program('固定计划', '', week)
        svc.save_day_plan('2026-10-30', week[4])
        self.call('PUT', '/coach/review/settings', json={'enabled': True, 'auto_apply': True})
        session = self.call('POST', '/today/start').json()
        ex = session['exercises'][0]
        for weight in (actual, actual + 2.5, actual):
            logged = self.call('POST', f"/exercises/{ex['id']}/sets", json={'weight': weight, 'reps': 8})
            self.assertEqual(logged.status_code, 200)
        script = Script(reply('keep', reviews=[vote()]))
        with mock.patch.object(ai, 'ensure_calories'), mock.patch.object(ai, '_complete', script):
            done = self.call('POST', f"/sessions/{session['id']}/finish")
        self.assertEqual(done.status_code, 200)
        report_url = f"/sessions/{session['id']}/report"
        report = self.call('GET', report_url).json()
        self.assertEqual(report['review']['decision'], 'confirmation_required')
        self.assertTrue(report['review']['can_apply'])
        self.assertEqual(len(script.calls), 1)
        self.assertEqual(json.loads(script.calls[0]['input'][1]['content'])['weight_gaps'][0]['working_weight'], actual)
        self.assertIn(f'{target}kg', report['content'])
        self.assertIn(f'{actual}kg', report['content'])
        self.assertIn('确认', report['content'])
        self.assertEqual(len(report['review']['changes']), 2)
        self.assertEqual(svc.get_active_program(), before)
        self.assertEqual(self.call('GET', '/days/2026-11-02/plan').json()['day']['exercises'][0]['weight'], target)
        job = f"/coach/review/{report['review']['id']}"
        self.assertEqual(self.call('POST', job + '/apply', user='bob').status_code, 404)
        self.assertEqual(self.call('POST', job + '/apply').json()['latest']['decision'], 'adjusted')
        self.assertEqual(self.call('POST', job + '/apply').status_code, 409)
        self.assertEqual(self.call('GET', report_url).json()['review']['decision'], 'adjusted')
        self.assertNotIn('待确认', self.call('GET', report_url).json()['content'])
        for i in (0, 4):
            self.assertEqual(self.call('GET', f'/program/days/{i}').json()['day']['exercises'][0]['weight'], actual)
        self.assertEqual(svc.get_active_program()['days'][2]['exercises'][1]['weight'], target)
        for day, expected in [('2026-10-26', target), ('2026-10-30', target), ('2026-11-02', actual)]:
            self.assertEqual(self.call('GET', f'/days/{day}/plan').json()['day']['exercises'][0]['weight'], expected)
        with on('2026-11-02'):
            started = ai.plan_today()
        self.assertEqual(started['exercises'][0]['target_weight'], actual)
        self.assertEqual(self.call('POST', job + '/undo').json()['latest']['decision'], 'undone')
        self.assertEqual(svc.get_active_program(), before)
        self.assertEqual(svc.get_session(started['id'])['exercises'][0]['target_weight'], actual)

    def test_next_workout_reviews_100_to_80_once_even_if_model_temporarily_unavailable(self):
        week = svc.get_active_program()['days']
        for i in (0, 4):
            week[i]['exercises'][0].update(weight=100, reps='8-10')
        svc.set_program('固定计划', '', week)

        def train(verdict):
            session = self.call('POST', '/today/start').json()
            ex = session['exercises'][0]
            for _ in range(3):
                result = self.call('POST', f"/exercises/{ex['id']}/sets", json={'weight': 80, 'reps': 8})
                self.assertEqual(result.status_code, 200)
            with mock.patch.object(ai, 'ensure_calories'), mock.patch.object(ai, '_complete', Script(reply(reviews=[verdict]))) as script:
                self.assertEqual(self.call('POST', f"/sessions/{session['id']}/finish").status_code, 200)
            self.assertEqual(len(script.calls), 1)
            return f"/sessions/{session['id']}/report"

        first = self.call('GET', train(vote())).json()
        applied = self.call('POST', f"/coach/review/{first['review']['id']}/apply")
        self.assertIn('下次', applied.json()['latest']['reason'])
        self.business_day = '2026-10-30'
        verdict = vote('keep', reason='末组仍能多做一次，当前重量可以保留。')
        path = train(verdict)
        report = self.call('GET', path).json()
        self.assertEqual(report['status'], 'ready')
        self.assertIn('100kg调到80kg', report['content'])
        self.assertIn('达标', report['content'])
        self.assertIn(verdict['reason'], report['content'])
        self.assertIn(verdict['reason'], report['review']['reason'])
        self.assertIn('记录核对', report['content'])
        [check] = report['review']['weight_followups']
        self.assertEqual((check['target_reps'], check['met_sets']), ('8-10', 3))
        self.assertEqual(self.call('GET', path, user='bob').status_code, 404)
        job = cr.enqueue_report(report['session_id'], manual=True, force=True)
        with mock.patch.object(ai, '_complete', side_effect=ai.QuotaExceeded('synthetic quota')):
            cr.run_one(job, include_delayed=True)
        failed = self.call('GET', path).json()
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('100kg调到80kg', failed['content'])
        self.assertIn('达标', failed['content'])
        self.assertIn('AI 复核未完成', failed['content'])
        self.assertNotIn(verdict['reason'], failed['content'])
        self.assertFalse(failed['details'])
        self.assertIsNone(failed['review']['ai_review'])
        with mock.patch.object(ai, 'ensure_calories'), mock.patch.object(ai, '_complete', Script(reply(reviews=[verdict]))):
            self.call('POST', path, params={'force': True})
        retried = self.call('GET', path).json()
        self.assertEqual(retried['status'], 'ready')
        self.assertEqual(retried['content'], report['content'])

    def test_finish_returns_brief_with_real_confirmation_and_undo_receipts(self):
        with on('2026-10-26'):
            svc.add_chat_message('coach', 'user', '本次合成反馈')
        session = self.call('POST', '/today/start').json()
        ex = session['exercises'][0]
        self.call('POST', f"/exercises/{ex['id']}/sets", json={'weight': 60, 'reps': 8, 'rpe': 9})
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 57.0
        scripted = Script(reply('adjust', plan))
        with mock.patch.object(ai, 'ensure_calories'), mock.patch.object(ai, '_complete', scripted):
            done = self.call('POST', f"/sessions/{session['id']}/finish", json={'notes': '当天合成备注'})
        self.assertEqual(done.status_code, 200)
        report = self.call('GET', f"/sessions/{session['id']}/report").json()
        self.assertEqual(report['status'], 'ready')
        self.assertEqual(report['review']['decision'], 'confirmation_required')
        self.assertEqual(len(scripted.calls), 1)
        self.assertIn('本次合成反馈', json.dumps(scripted.calls[0], ensure_ascii=False))
        self.assertEqual(svc.chat_history('coach'), [])
        job_id = report['review']['id']
        applied = self.call('POST', f'/coach/review/{job_id}/apply')
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.json()['latest']['decision'], 'adjusted')
        self.assertEqual(self.call('POST', f'/coach/review/{job_id}/apply').status_code, 409)
        unchanged = self.call('GET', f"/sessions/{session['id']}").json()
        self.assertEqual(unchanged['exercises'][0]['target_weight'], 60)
        self.assertEqual(len(unchanged['exercises'][0]['sets']), 1)
        undone = self.call('POST', f'/coach/review/{job_id}/undo')
        self.assertEqual(undone.status_code, 200)
        self.assertEqual(undone.json()['latest']['decision'], 'undone')

    def test_venue_change_after_home_load_prevents_stale_start_and_keeps_user_choice(self):
        before = self.call('GET', '/today').json()
        self.call('PUT', '/equipment', json={'ids': ['dumbbell']})
        stale = self.call('POST', '/today/start', params={'plan_revision': before['plan_revision']})
        self.assertEqual(stale.status_code, 409)
        today = self.call('GET', '/today').json()
        self.assertIsNone(today['session'])
        self.assertIn('杠铃卧推', today['equipment_conflicts'])
        response = self.call('POST', '/today/start', params={'plan_revision': today['plan_revision']})
        self.assertEqual(response.status_code, 200)
        session = response.json()
        self.assertEqual(session['planned_stretch_minutes'], 0)
        self.assertEqual([e['target_reps'] for e in session['exercises'] if e['kind'] == 'stretch'],
                         ['2分钟', '2分钟', '1分钟'])
        url = f"/sessions/{session['id']}/finish"
        for invalid in [-1, 121, True, 1.5]:
            self.assertEqual(self.call('POST', url, json={'stretch_minutes': invalid}).status_code, 422)
        with mock.patch.object(ai, 'ensure_calories'), mock.patch.object(ai, '_complete', Script(reply())):
            done = self.call('POST', url, json={'stretch_minutes': 4}).json()
        self.assertEqual((done['minutes'], done['stretch_minutes']), (4, 4))
        with db.connect() as conn:
            conn.execute("UPDATE session_report SET content='**本次情况** 很长的旧简报'")
            conn.execute("UPDATE coach_job SET result=json_remove(result, '$.ai_review')")
        report = self.call('GET', f"/sessions/{session['id']}/report").json()
        self.assertIn('旧版简报', report['content'])
        self.assertIsNone(report['review']['ai_review'])
        self.assertIn('没记组次', report['content'])
        self.assertIn('很长的旧简报', report['details'])
        self.assertIn('很长的旧简报', svc.get_report(session['id'])['content'])

    def test_today_shows_equipment_conflicts_before_any_training_start(self):
        self.call('PUT', '/equipment', json={'ids': []})
        today = self.call('GET', '/today').json()
        self.assertTrue(any('杠铃卧推' in item for item in today['plan_conflicts']))



if __name__ == '__main__':
    unittest.main()
