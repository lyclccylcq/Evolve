"""跨训练的固定计划改重回访。只用合成账号、临时数据库和模型替身。"""
import copy
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import Script, ai, db, fresh_db, make_program, svc
from test_stable_training import on
from test_coach_review import candidate, default_reply, reply, vote
from app import coach_review as cr, equipment, training_review as facts


class WeightFollowupTests(unittest.TestCase):
    def setUp(self):
        self.path = fresh_db()
        svc.set_equipment(list(equipment.BY_ID))
        self.program = make_program()
        cr.set_policy(True, True)

    def train(self, day, weights, reps=(8, 8, 8), rpe=None, edit=False):
        with on(day):
            session = ai.plan_today()
            ex = session['exercises'][0]
            if edit:
                svc.update_exercise(ex['id'], {'weight': 55})
            for weight, n in zip(weights, reps):
                svc.log_set(ex['id'], weight, n, rpe)
            svc.finish_session(session['id'])
            facts.sync_session(session['id'])
            sid = session['id']
            return sid, cr.enqueue_report(sid)

    def run_review(self, job, output=None):
        script = Script(output or default_reply(job))
        with db.connect() as conn:
            day = conn.execute("SELECT MAX(date) FROM session WHERE status='done'").fetchone()[0]
        with on(day, 13), mock.patch.object(ai, '_complete', script):
            self.assertTrue(cr.run_one(job, include_delayed=True))
        self.assertEqual(len(script.calls), 1)
        self.assertEqual(cr.view(job)['latest']['status'], 'ready')
        return json.loads(script.calls[0]['input'][1]['content'])

    def propose(self, weight=40):
        sid, job = self.train('2026-10-26', [weight] * 3)
        self.run_review(job)
        self.assertTrue(cr.view(job)['latest']['can_apply'])
        return sid, job

    def confirm(self, weight=40):
        sid, job = self.propose(weight)
        with on('2026-10-26', 12):
            cr.act(job, 'apply')
        return sid, job

    def test_confirmed_reduction_is_checked_once_across_days_and_restart(self):
        first, job = self.confirm()
        db.init_db()
        self.assertIn('下次', svc.get_report(first)['content'])
        self.assertIn('60kg调到40kg', ai.build_context('coach'))
        _, legs = self.train('2026-10-28', [80] * 3, (5, 5, 5))
        self.assertNotIn('weight_followups', self.run_review(legs))
        sid, next_job = self.train('2026-10-30', [40] * 3, (8, 8, 9), 7)
        payload = self.run_review(next_job)
        [check] = payload['weight_followups']
        self.assertEqual((check['exercise'], check['previous_weight'], check['target_weight']),
                         ('杠铃卧推', 60, 40))
        self.assertEqual((check['outcome'], check['met_sets']), ('met', 3))
        self.assertNotIn('template_sig', check)
        report = svc.get_report(sid)
        self.assertIn('60kg调到40kg', report['content'])
        self.assertIn('达标', report['content'])
        self.assertIn('上次改重', report['details'])
        self.assertIn('达标', cr.view(next_job)['latest']['reason'])
        self.assertIn('达标', ai.build_context('coach'))
        self.assertEqual(cr.enqueue_report(sid), next_job)
        with mock.patch.object(ai, '_complete', Script(default_reply(next_job))):
            self.assertEqual(cr.generate_report(sid, force=True), report['content'])
        _, later = self.train('2026-11-02', [40] * 3, rpe=7)
        self.assertNotIn('weight_followups', self.run_review(later))
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 40)
        with on('2026-11-03'):
            self.assertEqual(svc.get_day_plan('2026-11-06')['day']['exercises'][0]['weight'], 41)
        self.assertTrue(cr.view(job)['latest']['can_undo'])

    def test_manual_raise_excludes_warmup_and_an_auto_cut_still_needs_confirmation(self):
        first, _ = self.propose(80)
        manual = cr.request_review()['latest']['id']
        self.run_review(manual)
        cr.act(manual, 'apply')
        self.assertIn('下次', svc.get_report(first)['content'])
        sid, job = self.train('2026-10-30', [20, 80, 80, 80], (4, 8, 8, 9), 9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 76
        [check] = self.run_review(job, reply('adjust', plan, reviews=[vote()]))['weight_followups']
        self.assertEqual((check['minimum_weight'], check['outcome'], check['met_sets']), (80, 'hard', 3))
        self.assertIn('RPE', svc.get_report(sid)['content'])
        self.assertTrue(cr.view(job)['latest']['can_apply'])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 80)
        another = cr.request_review()['latest']['id']
        self.run_review(another, reply('adjust', plan, reviews=[vote()]))
        self.assertTrue(cr.view(another)['latest']['can_apply'])
        cr.act(job, 'discard')
        self.assertIn('达标', svc.get_report(sid)['content'])

    def test_incomplete_then_corrected_evidence_replaces_the_same_result(self):
        self.confirm(80)
        sid, job = self.train('2026-10-30', [80])
        [check] = self.run_review(job)['weight_followups']
        self.assertEqual(check['outcome'], 'incomplete')
        self.assertIn('暂时无法判断', svc.get_report(sid)['content'])
        ex = svc.get_session(sid)['exercises'][0]
        svc.log_set(ex['id'], 80, 7)
        svc.log_set(ex['id'], 80, 6)
        facts.sync_session(sid)
        opinion = vote('insufficient', reason='末组次数下降，是否因为做起来吃力？')
        [check] = self.run_review(cr.enqueue_report(sid), reply(reviews=[opinion]))['weight_followups']
        self.assertEqual((check['outcome'], check['met_sets']), ('below', 1))
        self.assertIn('吃力', svc.get_report(sid)['content'])
        for item in svc.get_session(sid)['exercises'][0]['sets'][1:]:
            svc.delete_set(item['id'])
            svc.log_set(ex['id'], 80, 8)
        facts.sync_session(sid)
        [check] = self.run_review(cr.enqueue_report(sid))['weight_followups']
        self.assertEqual(check['outcome'], 'met')
        self.assertNotIn('吃力', svc.get_report(sid)['content'])
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM coach_weight_followup").fetchone()[0], 1)

    def test_model_can_keep_new_target_despite_a_new_gap(self):
        self.confirm(80)
        sid, job = self.train('2026-10-30', [70] * 3)
        opinion = vote('keep', reason='这是临时减量日，新目标仍然合适。')
        payload = self.run_review(job, reply(reviews=[opinion]))
        self.assertEqual(payload['weight_followups'][0]['met_sets'], 0)
        self.assertEqual(payload['weight_gaps'][0]['working_weight'], 70)
        self.assertIn(opinion['reason'], svc.get_report(sid)['content'])
        self.assertFalse(cr.view(job)['latest']['can_apply'])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 80)

    def test_followup_plan_must_agree_with_the_explicit_weight_opinion(self):
        self.confirm(80)
        sid, job = self.train('2026-10-30', [80] * 3, rpe=9)
        plan = candidate()
        plan['days'][0]['exercises'][0]['weight'] = 76
        with mock.patch.object(ai, '_complete', Script(reply('adjust', plan, reviews=[vote('keep')]))):
            self.assertTrue(cr.run_one(job, include_delayed=True))
        self.assertEqual(svc.get_report(sid)['status'], 'pending')
        self.assertFalse(cr.view(job)['latest']['can_apply'])
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 80)

    def test_next_gap_has_one_confirmation_and_starts_a_new_followup(self):
        self.confirm(80)
        sid, job = self.train('2026-10-30', [70] * 3)
        payload = self.run_review(job)
        self.assertEqual(payload['weight_followups'][0]['outcome'], 'below')
        self.assertEqual(payload['weight_gaps'][0]['working_weight'], 70)
        self.assertIn('60kg调到80kg', svc.get_report(sid)['content'])
        self.assertIn('确认', svc.get_report(sid)['content'])
        self.assertEqual(cr.view(job)['latest']['decision'], 'confirmation_required')
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 80)
        cr.act(job, 'apply')
        self.assertEqual(svc.get_active_program()['days'][0]['exercises'][0]['weight'], 70)
        _, next_job = self.train('2026-11-02', [70] * 3)
        [item] = self.run_review(next_job)['weight_followups']
        self.assertEqual((item['previous_weight'], item['target_weight'], item['outcome']), (80, 70, 'met'))

    def test_one_off_edited_missing_and_different_set_targets_do_not_consume_followup(self):
        week = copy.deepcopy(self.program['days'])
        week[2]['exercises'][0] = dict(week[0]['exercises'][0], reps='12', weight=40)
        svc.set_program('固定计划', '', week)
        self.confirm()
        svc.save_day_plan('2026-10-30', svc.get_active_program()['days'][4])
        for day, weights, edit in [('2026-10-28', [40]*3, False), ('2026-10-30', [40]*3, False),
                                   ('2026-11-02', [40]*3, True), ('2026-11-06', [], False)]:
            _, job = self.train(day, weights, edit=edit)
            self.assertNotIn('weight_followups', self.run_review(job), day)
        _, partial = self.train('2026-11-09', [40, 40])
        self.assertEqual(self.run_review(partial)['weight_followups'][0]['outcome'], 'incomplete')
        _, complete = self.train('2026-11-13', [40]*3)
        self.assertEqual(self.run_review(complete)['weight_followups'][0]['outcome'], 'met')

    def test_ignore_undo_plan_change_and_deleted_or_corrected_sources_stop_tracking(self):
        for mode in ('pending', 'discard', 'undo', 'replace', 'edit_back', 'delete', 'correction', 'reset'):
            with self.subTest(mode=mode):
                fresh_db()
                make_program()
                sid, job = self.propose()
                if mode == 'discard':
                    cr.act(job, 'discard')
                elif mode != 'pending':
                    cr.act(job, 'apply')
                if mode == 'undo':
                    cr.act(job, 'undo')
                if mode == 'replace':
                    svc.set_program('新计划', '', svc.get_active_program()['days'])
                if mode == 'edit_back':
                    before = svc.get_active_program()
                    for i in (0, 4):
                        svc.update_program_day(i, self.program['days'][i])
                    svc.update_program_day(4, before['days'][4])
                if mode == 'delete':
                    svc.delete_session(sid)
                if mode == 'correction':
                    svc.delete_set(svc.get_session(sid)['exercises'][0]['sets'][0]['id'])
                if mode == 'reset':
                    svc.reset('profile')
                self.assertNotIn('已确认的固定计划改重', ai.build_context('coach'))
                _, later = self.train('2026-10-30', [40] * 3)
                self.assertNotIn('weight_followups', self.run_review(later))

    def test_multiple_prescriptions_are_checked_independently_and_accounts_are_isolated(self):
        self.train('2026-10-26', [70]*3)
        self.train('2026-10-28', [60]*3, (5, 5, 5))
        job = cr.request_review()['latest']['id']
        self.run_review(job)
        cr.act(job, 'apply')
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM coach_weight_followup").fetchone()[0], 2)
        fresh_db()
        make_program()
        self.assertNotIn('已确认的固定计划改重', ai.build_context('coach'))
        db.use(self.path)
        for day, weight, name, reps in [('2026-10-30', 70, '杠铃卧推', 8), ('2026-11-04', 60, '深蹲', 5)]:
            _, job = self.train(day, [weight]*3, (reps,)*3)
            [check] = self.run_review(job)['weight_followups']
            self.assertEqual(check['exercise'], name)

    def test_rolls_back_a_plan_when_remembering_the_decision_fails(self):
        _, job = self.propose()
        with db.connect() as conn:
            conn.execute("CREATE TRIGGER reject_memory BEFORE INSERT ON coach_weight_followup BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            cr.act(job, 'apply')
        self.assertEqual(svc.get_active_program(), self.program)
        self.assertTrue(cr.view(job)['latest']['can_apply'])

    def test_confirmation_precedes_start_even_when_old_and_new_target_coincide(self):
        week = copy.deepcopy(self.program['days'])
        week[4]['exercises'][0]['weight'] = 40
        svc.set_program('周一调整，周五原本就是40', '', week)
        _, job = self.propose()
        with on('2026-10-30'):
            active = ai.plan_today()
            self.assertEqual(active['exercises'][0]['target_weight'], 40)
            cr.act(job, 'apply')
            for _ in range(3):
                svc.log_set(active['exercises'][0]['id'], 40, 8)
            svc.finish_session(active['id'])
            facts.sync_session(active['id'])
            old_job = cr.enqueue_report(active['id'])
        self.assertNotIn('weight_followups', self.run_review(old_job))
        _, future = self.train('2026-11-02', [40] * 3)
        self.assertEqual(self.run_review(future)['weight_followups'][0]['outcome'], 'met')

    def test_undo_during_analysis_rejects_the_old_snapshot_and_no_followup_survives(self):
        _, job = self.confirm()
        sid, followup = self.train('2026-10-30', [40] * 3)
        def undo(*args, **kwargs):
            cr.act(job, 'undo')
            return reply(reviews=[vote('keep')])
        with mock.patch.object(ai, '_complete', side_effect=undo):
            cr.run_one(followup, include_delayed=True)
        self.assertEqual(cr.view(followup)['latest']['status'], 'superseded')
        current = svc.get_report(sid)['coach_job_id']
        self.assertNotEqual(current, followup)
        self.assertNotIn('weight_followups', self.run_review(current))
        self.assertNotIn('上次从', svc.get_report(sid)['content'])
        self.assertEqual(svc.get_active_program(), self.program)

    def test_confirmed_small_change_is_tracked_but_automatic_changes_are_not(self):
        for automatic in (True, False):
            with self.subTest(automatic=automatic):
                fresh_db()
                make_program()
                svc.set_equipment(list(equipment.BY_ID))
                cr.set_policy(True, automatic)
                _, job = self.train('2026-10-26', [60]*3, rpe=9)
                plan = candidate()
                plan['days'][4]['exercises'][0]['weight'] = 57
                self.run_review(job, reply('adjust', plan))
                if not automatic:
                    cr.act(job, 'apply')
                self.assertEqual(cr.view(job)['latest']['decision'], 'adjusted')
                _, later = self.train('2026-10-30', [57]*3)
                result = self.run_review(later)
                self.assertEqual('weight_followups' in result, not automatic)

    def test_schema_upgrade_keeps_old_receipts_and_does_not_replay_them(self):
        sid, job = self.confirm(80)
        # 模拟已有版本回执、尚无跟进表的旧库。只操作本测试的临时文件。
        with db.connect() as conn:
            conn.execute('DROP TABLE coach_weight_followup')
        db.init_db()
        db.init_db()
        with db.connect() as conn:
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM coach_weight_followup').fetchone()[0], 0)
        self.assertEqual(svc.get_session(sid)['exercises'][0]['target_weight'], 60)
        self.assertTrue(cr.view(job)['latest']['can_undo'])
        self.assertEqual(cr.act(job, 'undo')['latest']['decision'], 'undone')

    def test_deleting_the_observation_does_not_leave_the_conclusion_in_context(self):
        self.confirm()
        sid, job = self.train('2026-10-30', [40] * 3)
        self.run_review(job)
        self.assertIn('60kg调到40kg', ai.build_context('coach'))
        svc.delete_session(sid)
        self.assertNotIn('60kg调到40kg', ai.build_context('coach'))
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM coach_weight_followup').fetchone()[0], 0)
