"""稳定的计划、按实际记录同步的事实、按规则采用的下次目标。"""
import hashlib
import json
import sys
import unittest
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import (TMP, TOKENS, WEEK, Script, ai, clock, db, fresh_db, make_program, say, svc,  # noqa: E402
                     write_users_file)

from app import training_review as review  # noqa: E402
from app import coach_review, ai_config  # noqa: E402
from support import fc, resp  # noqa: E402


def brief_reply(attention="注意实际完成情况。"):
    return resp(fc("review_training", {
        "summary": "本次训练记录已复核。", "attention": attention,
        "decision": "keep", "reason": "需要两次按同样安排完成的训练，当前保持原目标。",
        "plan": None,
    }, "review-1"))

SYD = "Australia/Sydney"
BENCH = "杠铃卧推"
CHEST_STRETCHES = ["扶墙拉伸胸肌", "横臂拉伸肩后侧", "过顶拉伸肱三头肌"]
CARDIO_STRETCHES = ["扶墙拉伸小腿", "站姿拉伸大腿前侧", "坐姿拉伸大腿后侧"]
GOOD = [(60, 8, 7), (60, 8, 7.5), (60, 8, 8)]  # 3 组都做到 8 次、RPE ≤ 8


@contextmanager
def on(day: str, hour: int = 10):
    """悉尼当地某天某个钟点（10-11 月是夏令时 +11）"""
    with clock.using(SYD, datetime.fromisoformat(f"{day}T{hour:02d}:00:00+11:00")):
        yield


def template_hash() -> str:
    with db.connect() as conn:
        rows = [tuple(r) for r in conn.execute("SELECT id, name, description, days, active FROM program ORDER BY id")]
    return hashlib.sha256(repr(rows).encode()).hexdigest()


def targets() -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM next_target ORDER BY id")]


class Base(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.program = make_program()

    def start(self, day: str) -> dict:
        with on(day):
            return ai.plan_today()

    def train(self, day: str, sets=GOOD, name=BENCH) -> dict:
        """按计划开始那天的训练，给 name 这个动作记 sets，完成并同步（和 /finish 接口一样）"""
        with on(day):
            s = ai.plan_today()
            ex = next(e for e in s["exercises"] if e["name"] == name)
            for weight, reps, rpe in sets:
                svc.log_set(ex["id"], weight, reps, rpe)
        with on(day, 11):
            svc.finish_session(s["id"])
            review.after_change(s["id"])
        return svc.get_session(s["id"])

    def bench(self, session: dict) -> dict:
        return next(e for e in session["exercises"] if e["name"] == BENCH)


class StablePlanTest(Base):
    def test_start_copies_saved_prescription_without_model(self):
        results = []
        for model, complete in (("model-a", Script()), ("model-b", Script()),
                                ("offline", mock.Mock(side_effect=RuntimeError("offline")))):
            with self.subTest(model=model):
                fresh_db()
                make_program()
                before = template_hash()
                if model == "offline":
                    ai_config.delete()
                else:
                    ai_config.save(ai_config.Config("https://api.example.com/v1/", model, "responses", "synthetic-key"))
                with mock.patch.object(ai, "_complete", complete):
                    s = self.start("2026-10-26")  # 周一
                    ai.ensure_weekly_program(svc.get_active_program())  # 训练页 / 计划页读一次
                calls = complete.calls if isinstance(complete, Script) else complete.call_args_list
                self.assertEqual(len(calls), 0)  # 不调用 AI
                self.assertEqual(template_hash(), before)  # 周计划没有被改写
                results.append([(e["name"], e["kind"], e["target_sets"], e["target_reps"], e["target_weight"],
                                 e["target_source"]) for e in s["exercises"]])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], results[2])
        self.assertEqual(results[0], [(BENCH, "strength", 3, "8", 60, "template")] + [
            (name, "stretch", 1, duration, 0, "template")
            for name, duration in zip(CHEST_STRETCHES, ("2分钟", "2分钟", "1分钟"))])

    def test_legacy_cycle_is_used_as_a_fixed_week_without_rewriting(self):
        days = [{"name": "上肢", "focus": "胸", "exercises": [WEEK[0]["exercises"][0]]},
                {"name": "下肢", "focus": "腿", "exercises": [WEEK[2]["exercises"][0]]}]
        with db.connect() as conn:
            conn.execute("UPDATE program SET active = 0")
            conn.execute("INSERT INTO program (name, description, days) VALUES ('旧规划', '', ?)",
                         (json.dumps(days, ensure_ascii=False),))
        before = template_hash()
        with mock.patch.object(ai, "_complete", Script()):
            view = ai.ensure_weekly_program(svc.get_active_program())
            first = self.start("2026-10-26")  # 周一：第一个力量日
        self.assertEqual(len(view["days"]), 7)
        self.assertTrue(view["legacy_cycle"])
        self.assertEqual(template_hash(), before)
        self.assertEqual([e["name"] for e in first["exercises"]], [BENCH] + CHEST_STRETCHES)
        self.assertEqual(svc.get_active_program()["days"], days)

    def test_rest_day_and_extra_training_use_fixed_sessions(self):
        svc.set_equipment(["elliptical"])
        with mock.patch.object(ai, "_complete", Script()):
            rest = self.start("2026-10-29")  # 周四休息日
            self.assertEqual(rest["title"], "休息日加练：有氧（中低强度）")
            self.assertEqual([e["name"] for e in rest["exercises"]],
                             [e["name"] for e in review.LIGHT_SESSION] + CARDIO_STRETCHES)
            with on("2026-10-29", 11):
                svc.finish_session(rest["id"])
            again = self.start("2026-10-29")
        self.assertTrue(again["title"].startswith("加练："))
        self.assertIn("今天已经练过", again["notes"])

    def test_light_training_without_elliptical_uses_available_bodyweight_options(self):
        svc.set_equipment([])
        with mock.patch.object(ai, "_complete", Script()) as model:
            session = self.start("2026-10-29")
        self.assertEqual(len(model.calls), 0)
        self.assertEqual([e["name"] for e in session["exercises"]], ["动态热身", "快走", "平板支撑"] + CARDIO_STRETCHES)

    def test_missing_plan_is_actionable(self):
        svc.reset("plans")
        with self.assertRaises(svc.NotFound) as e:
            self.start("2026-10-26")
        self.assertIn("教练", str(e.exception))

    def test_cancelled_day_is_restored_only_by_explicit_start(self):
        with on("2026-10-26"):
            svc.cancel_day("2026-10-26")
            svc.cancel_day("2026-10-27")
            ai.ensure_weekly_program(svc.get_active_program())
            self.assertTrue(svc.is_cancelled("2026-10-26"))  # 读计划不会恢复
            ai.plan_today()
        self.assertFalse(svc.is_cancelled("2026-10-26"))
        self.assertTrue(svc.is_cancelled("2026-10-27"))


class FactsTest(Base):
    def performance(self, session_id):
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM set_performance WHERE session_id = ? ORDER BY set_index", (session_id,))]

    def test_finish_writes_per_set_facts_strength_and_week(self):
        s = self.train("2026-10-26")
        perf = self.performance(s["id"])
        self.assertEqual([(p["weight"], p["reps"], p["rpe"], p["set_index"]) for p in perf],
                         [(60, 8, 7, 1), (60, 8, 7.5, 2), (60, 8, 8, 3)])
        revision = review.data_revision(s["id"])
        self.assertEqual({p["revision"] for p in perf}, {revision})
        self.assertEqual({p["date"] for p in perf}, {"2026-10-26"})
        info = review.session_review(s["id"])
        self.assertTrue(info["synced"])
        self.assertEqual(info["evaluations"], {BENCH: "需要两次按同样安排完成的训练"})
        strength = svc.get_strength(BENCH)
        self.assertEqual((strength["weight"], strength["reps"], strength["source"], strength["date"]),
                         (60, 8, "session", "2026-10-26"))
        with on("2026-10-27"):
            week = review.weekly_summary()
        self.assertEqual((week["week_start"], week["sessions"], week["strength_sets"], week["volume_kg"]),
                         ("2026-10-26", 1, 3, 1440))

    def test_correction_after_finish_resyncs_and_repeat_is_idempotent(self):
        s = self.train("2026-10-26")
        first = review.session_review(s["id"])
        review.after_change(s["id"])  # 重复同步同一个版本：没有变化
        self.assertEqual(review.session_review(s["id"])["synced_at"], first["synced_at"])
        ex = self.bench(s)
        with on("2026-10-26", 20):
            added = svc.log_set(ex["id"], 62.5, 6, 9)["exercises"][0]["sets"][-1]["id"]  # 补记一组
            review.after_change(s["id"])
        self.assertEqual(len(self.performance(s["id"])), 4)
        self.assertNotEqual(review.session_review(s["id"])["revision"], first["revision"])
        self.assertEqual((svc.get_strength(BENCH)["weight"], svc.get_strength(BENCH)["reps"]), (62.5, 6))
        with on("2026-10-26", 21):
            svc.delete_set(added)
            review.after_change(s["id"])
        self.assertEqual(len(self.performance(s["id"])), 3)
        self.assertEqual(svc.get_strength(BENCH)["weight"], 60)

    def test_timed_and_active_sessions_are_not_strength_facts(self):
        s = self.train("2026-10-27", sets=[(0, 30, None)], name="椭圆机")  # 周二有氧
        self.assertEqual(self.performance(s["id"]), [])
        self.assertIsNone(svc.get_strength("椭圆机"))
        with on("2026-10-30"):
            active = ai.plan_today()
            svc.log_set(self.bench(active)["id"], 60, 8, 7)
        self.assertIsNone(review.sync_session(active["id"]))  # 进行中的训练不同步
        self.assertEqual(self.performance(active["id"]), [])

    def test_report_failure_keeps_facts(self):
        s = self.train("2026-10-26")
        with mock.patch.object(ai, "_complete", mock.Mock(side_effect=RuntimeError("offline"))):
            with self.assertRaises(RuntimeError):
                ai.generate_report(s["id"])
            pending = svc.get_report(s["id"])
            self.assertEqual(pending["status"], "pending")
            for _ in range(coach_review.MAX_ATTEMPTS - 1):
                coach_review.run_one(pending["coach_job_id"], include_delayed=True)
        self.assertEqual(svc.get_report(s["id"])["status"], "failed")
        self.assertEqual(len(self.performance(s["id"])), 3)
        self.assertEqual(svc.get_strength(BENCH)["weight"], 60)

    def test_report_states_facts_and_unadopted_suggestions(self):
        from app import equipment
        svc.set_equipment(list(equipment.BY_ID))
        s = self.train("2026-10-26")
        with mock.patch.object(ai, "_complete", Script(brief_reply("卧推可以试 65kg，但本次没有采用这项建议。"))):
            content = ai.generate_report(s["id"])
        report = svc.get_report(s["id"])
        self.assertEqual((report["status"], report["revision"]), ("ready", review.data_revision(s["id"])))
        self.assertIn("杠铃卧推：记录了 3 组", report["details"])
        self.assertIn("60kg×8", report["details"])
        self.assertIn("保持当前计划", report["details"])
        self.assertIn("需要两次按同样安排完成的训练", report["details"])
        self.assertNotIn("65kg", content)
        self.assertNotIn("保持当前计划", content)
        self.assertNotIn("已调整下次安排", content)
        self.assertEqual(targets(), [])  # 报告里的 65kg 不会变成目标

    def test_sets_changed_while_report_generates_mark_it_outdated(self):
        s = self.train("2026-10-26")
        ex = self.bench(s)

        def complete(messages, **kwargs):
            with on("2026-10-26", 12):
                svc.log_set(ex["id"], 60, 8, 7)  # 生成报告期间又补记了一组
            return brief_reply()

        with mock.patch.object(ai, "_complete", complete):
            with self.assertRaises(RuntimeError):
                ai.generate_report(s["id"])
        current = svc.get_report(s["id"])
        self.assertEqual(current["status"], "pending")
        self.assertEqual(current["revision"], review.data_revision(s["id"]))
        with db.connect() as conn:
            old = conn.execute("SELECT status FROM coach_job WHERE source_id=? ORDER BY id LIMIT 1", (s["id"],)).fetchone()
        self.assertEqual(old["status"], "superseded")
        # 晚到的旧报告不能覆盖已经开始的新一轮生成
        svc.set_report(s["id"], "pending", revision="newer")
        self.assertEqual(svc.save_report(s["id"], "older", "旧内容", "older"), "superseded")
        self.assertEqual(svc.get_report(s["id"])["status"], "pending")

    def test_users_are_isolated(self):
        mine = db._current.get()
        self.train("2026-10-26")
        self.train("2026-10-30")
        self.assertEqual(len(targets()), 1)
        fresh_db()
        make_program()
        self.assertEqual(targets(), [])
        self.assertEqual(self.bench(self.start("2026-11-02"))["target_weight"], 60)
        db.use(mine)
        self.assertEqual(len(targets()), 1)

    def test_old_database_is_upgraded(self):
        with db.connect() as conn:
            for table in ("set_performance", "session_review", "weekly_review", "next_target"):
                conn.execute(f"DROP TABLE {table}")
            for col in ("prescription_sig", "target_source", "next_target_id"):
                conn.execute(f"ALTER TABLE session_exercise DROP COLUMN {col}")
            for col in ("revision", "generated_date"):
                conn.execute(f"ALTER TABLE session_report DROP COLUMN {col}")
        added = db.init_db()
        self.assertTrue({"session_exercise.prescription_sig", "session_report.revision"} <= added)
        s = self.train("2026-10-26")
        self.assertEqual(review.session_review(s["id"])["synced"], True)


class ProgressionTest(Base):
    def test_next_week_previews_the_adopted_load_without_rewriting_template_or_date_overrides(self):
        self.train("2026-10-26")
        self.train("2026-10-30")
        with on("2026-10-31"):
            svc.save_day_plan("2026-11-06", self.program["days"][4])
            for day, expected in [("2026-10-19", 60), ("2026-10-26", 60), ("2026-11-02", 61.5), ("2026-11-06", 60)]:
                self.assertEqual(svc.get_day_plan(day)["day"]["exercises"][0]["weight"], expected, day)
            self.assertEqual(svc.program_slot(svc.get_active_program(), 0)["day"]["exercises"][0]["weight"], 60)
        self.assertEqual(self.bench(self.start("2026-11-02"))["target_weight"], 61.5)

    def test_two_qualifying_sessions_adopt_a_traceable_target(self):
        mon = self.train("2026-10-26")
        fri = self.train("2026-10-30")  # 周一、周五同样的处方
        [t] = targets()
        self.assertEqual((t["exercise"], t["weight"], t["previous_weight"], t["status"], t["iso_week"], t["rule"]),
                         (BENCH, 61.5, 60, "active", "2026-W44", review.RULE))
        self.assertEqual([s["session_id"] for s in json.loads(t["sources"])], [fri["id"], mon["id"]])
        self.assertEqual([s["revision"] for s in json.loads(t["sources"])],
                         [review.data_revision(fri["id"]), review.data_revision(mon["id"])])
        self.assertEqual(review.session_review(fri["id"])["evaluations"], {BENCH: "adopted"})
        # 之后新建的训练用目标重量；之前的训练不变；力量数据不按目标改
        nxt = self.bench(self.start("2026-11-02"))
        self.assertEqual((nxt["target_weight"], nxt["target_source"], nxt["next_target_id"]), (61.5, "adopted", t["id"]))
        self.assertEqual([self.bench(svc.get_session(s["id"]))["target_weight"] for s in (mon, fri)], [60, 60])
        self.assertEqual(svc.get_strength(BENCH)["weight"], 60)
        self.assertEqual(svc.get_active_program()["days"][0]["exercises"][0]["weight"], 60)  # 周计划模板不改

    def test_next_increase_needs_two_new_sessions_at_the_new_weight(self):
        self.train("2026-10-26")
        self.train("2026-10-30")
        heavy = [(61.5, 8, 7)] * 3
        self.train("2026-11-02", heavy)
        self.assertEqual([t["weight"] for t in targets()], [61.5])  # 一次 61.5 不够
        self.train("2026-11-06", heavy)
        self.assertEqual([(t["weight"], t["status"]) for t in targets()], [(61.5, "superseded"), (63, "active")])

    def test_insufficient_evidence_keeps_the_prescription(self):
        cases = {
            "有的组没记 RPE": [(60, 8, 7), (60, 8, None), (60, 8, 7)],
            "有的组 RPE 超过 8": [(60, 8, 7), (60, 8, 9), (60, 8, 7)],
            "有的组没做到 8 次": [(60, 8, 7), (60, 7, 7), (60, 8, 7)],
            "有计划的组没有做": [(60, 8, 7), (60, 8, 7)],
            "有的组重量低于目标": [(60, 8, 7), (57.5, 8, 7), (60, 8, 7)],
        }
        for reason, second in cases.items():
            with self.subTest(reason=reason):
                fresh_db()
                make_program()
                self.train("2026-10-26")
                fri = self.train("2026-10-30", second)
                self.assertEqual(targets(), [])
                self.assertEqual(review.session_review(fri["id"])["evaluations"], {BENCH: reason})
                self.assertEqual(self.bench(self.start("2026-11-02"))["target_weight"], 60)

    def test_edited_or_coach_planned_sessions_are_not_evidence(self):
        self.train("2026-10-26")
        with on("2026-10-30"):
            s = ai.plan_today()
            ex = self.bench(s)
            svc.update_exercise(ex["id"], {"weight": 62.5})  # 今天临时改了重量
            for w, r, rpe in [(62.5, 8, 7)] * 3:
                svc.log_set(ex["id"], w, r, rpe)
            svc.finish_session(s["id"])
            review.after_change(s["id"])
        self.assertEqual(self.bench(svc.get_session(s["id"]))["target_source"], "edited")
        self.assertEqual(targets(), [])

    def session(self, day, exercises, weight):
        """直接按给定的动作建一次训练（不经过开始训练），每组都按 weight 做满 8 次、RPE 7"""
        program = svc.get_active_program()
        with on(day):
            s = svc.create_session("上肢", exercises, program["id"], 0)
            ex = self.bench(s)
            self.assertEqual(ex["target_weight"], weight)
            for _ in range(3):
                svc.log_set(ex["id"], weight, 8, 7)
        with on(day, 11):
            svc.finish_session(s["id"])
            review.after_change(s["id"])
        return s

    def test_once_per_exercise_per_iso_week(self):
        program = svc.get_active_program()
        for day, weight in (("2026-10-26", 60), ("2026-10-27", 60), ("2026-10-28", 61.5)):
            self.session(day, review.prescribe(program, program["days"][0]), weight)  # 周二采用 61.5
        thu = self.session("2026-10-29", review.prescribe(program, program["days"][0]), 61.5)
        self.assertEqual([(t["weight"], t["iso_week"]) for t in targets()], [(61.5, "2026-W44")])  # 同一周不再加
        info = review.session_review(thu["id"])
        self.assertTrue(info["synced"])  # 这次的事实照常同步
        self.assertEqual(info["evaluations"], {BENCH: "这个动作这周已经调整过一次"})

    def test_sessions_at_a_superseded_weight_do_not_advance_again(self):
        self.train("2026-10-26")
        self.train("2026-10-30")  # 采用 61.5
        program = svc.get_active_program()
        stale = [dict(e, prescription_sig=review.template_sig(program["id"], e), target_source="template")
                 for e in program["days"][0]["exercises"]]  # 之后还是按旧的 60kg 练了两次
        self.session("2026-11-02", stale, 60)
        last = self.session("2026-11-03", stale, 60)
        self.assertEqual([(t["weight"], t["status"]) for t in targets()], [(61.5, "active")])
        self.assertEqual(review.session_review(last["id"])["evaluations"], {BENCH: "这两次训练的重量已经调整过"})

    def test_repeated_sync_and_reports_do_not_compound(self):
        self.train("2026-10-26")
        fri = self.train("2026-10-30")
        for _ in range(3):
            review.after_change(fri["id"])
            with mock.patch.object(ai, "_complete", Script(brief_reply())):
                ai.generate_report(fri["id"])
        self.assertEqual([(t["weight"], t["status"]) for t in targets()], [(61.5, "active")])

    def test_correction_that_breaks_evidence_revokes_target(self):
        self.train("2026-10-26")
        fri = self.train("2026-10-30")
        with on("2026-10-30", 20):
            svc.log_set(self.bench(fri)["id"], 60, 5, 9.5)  # 补记了一组很吃力的
            review.after_change(fri["id"])
        self.assertEqual(targets()[0]["status"], "revoked")
        self.assertEqual(self.bench(self.start("2026-11-02"))["target_weight"], 60)

    def test_correction_that_keeps_evidence_keeps_target(self):
        self.train("2026-10-26")
        fri = self.train("2026-10-30")
        with on("2026-10-30", 20):
            svc.log_set(self.bench(fri)["id"], 60, 8, 6)
            review.after_change(fri["id"])
        [t] = targets()
        self.assertEqual(t["status"], "active")
        self.assertEqual(json.loads(t["sources"])[0]["revision"], review.data_revision(fri["id"]))
        self.assertEqual(review.session_review(fri["id"])["evaluations"], {BENCH: "adopted"})

    def test_explicit_plan_change_invalidates_targets(self):
        self.train("2026-10-26")
        self.train("2026-10-30")
        with on("2026-10-31"):
            ai._run_tool("set_program", {"name": "新计划", "description": "", "days": json.loads(json.dumps(WEEK))})
        self.assertEqual(targets()[0]["status"], "invalidated")
        self.assertEqual(self.bench(self.start("2026-11-02"))["target_weight"], 60)

    def test_small_weights_keep_the_target(self):
        light = [dict(d, exercises=[dict(e, weight=8) for e in d["exercises"]]) for d in WEEK]
        svc.set_program("轻重量", "", json.loads(json.dumps(light, ensure_ascii=False)))
        self.train("2026-10-26", [(8, 8, 7)] * 3)
        fri = self.train("2026-10-30", [(8, 8, 7)] * 3)
        self.assertEqual(targets(), [])
        self.assertEqual(review.session_review(fri["id"])["evaluations"], {BENCH: "加重幅度不到 0.25kg，保持现在的重量"})

    def test_upper_reps(self):
        self.assertEqual([review.upper_reps(x) for x in ("8", "8-10", "10~12", "6 次", "30秒", "力竭", "", None)],
                         [8, 10, 12, 6, None, None, None, None])


class ReadModelTest(Base):
    def test_strength_details_review_and_coach_context(self):
        self.train("2026-10-26")
        fri = self.train("2026-10-30")
        [row] = [r for r in review.strength_details(svc.list_strength()) if r["exercise"] == BENCH]
        self.assertEqual(row["last_session_date"], "2026-10-30")
        self.assertEqual([(s["weight"], s["reps"], s["rpe"]) for s in row["last_sets"]], GOOD)
        self.assertEqual((row["next_target"]["weight"], row["next_target"]["previous_weight"]), (61.5, 60))
        info = review.session_review(fri["id"])
        self.assertEqual(len(info["performance"]), 3)
        self.assertEqual(info["targets"][0]["status"], "active")
        with on("2026-10-31"):
            self.assertIn(f"{BENCH}: 下次 61.5kg", ai.build_context("coach"))
            week = review.weekly_summary()
        self.assertEqual((week["sessions"], week["strength_sets"]), (2, 6))
        self.assertEqual(week["exercises"][BENCH]["best"], [60, 8])


try:
    from fastapi.testclient import TestClient
except Exception:  # httpx 没装时跳过 HTTP 层测试
    TestClient = None


@unittest.skipIf(TestClient is None, "fastapi.testclient 不可用")
class ApiTest(unittest.TestCase):
    """接口层：开始 → 记录 → 完成（报告生成失败）→ 复盘、周汇总、力量数据都按实际记录返回"""

    @classmethod
    def setUpClass(cls):
        from app import main, users
        cls._patches = [
            mock.patch.object(users, "USERS_FILE", write_users_file()),
            mock.patch.object(users, "USERS_DIR", TMP / "users-stable"),
            mock.patch.object(users, "_cache", (-1.0, {})),
        ]
        for p in cls._patches:
            p.start()
        cls.users = users
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls._patches):
            p.stop()

    def call(self, method, path, **kwargs):
        headers = {"Authorization": f"Bearer {TOKENS['alice']}", "X-Timezone": SYD}
        return self.client.request(method, "/api" + path, headers=headers, **kwargs)

    def test_start_finish_and_review_endpoints(self):
        self.assertEqual(self.call("POST", "/today/start").status_code, 404)  # 还没有计划
        mine = db._current.get()
        db.use(self.users.resolve(TOKENS["alice"]))
        make_program()
        db.use(mine)
        offline = mock.Mock(side_effect=RuntimeError("offline"))
        with mock.patch.object(ai, "_complete", offline):
            session = self.call("POST", "/today/start").json()
            self.assertEqual(self.call("POST", "/today/start").json()["id"], session["id"])  # 重复开始返回同一次
            self.assertEqual(offline.call_count, 0)  # 开始训练不调用 AI
            added = self.call("POST", f"/sessions/{session['id']}/exercises",
                              json={"name": BENCH, "sets": 3, "reps": "8", "weight": 60}).json()
            ex_id = added["exercises"][-1]["id"]
            self.assertEqual(self.call("POST", f"/exercises/{ex_id}/sets",
                                       json={"weight": 60, "reps": 8, "rpe": 7}).status_code, 200)
            done = self.call("POST", f"/sessions/{session['id']}/finish", json={})
            self.assertEqual(done.status_code, 200)
            # 完成后补记一组：事实跟着更新
            self.call("POST", f"/exercises/{ex_id}/sets", json={"weight": 62.5, "reps": 6, "rpe": 8})
        info = self.call("GET", f"/sessions/{session['id']}/review").json()
        self.assertTrue(info["synced"])
        self.assertEqual([(p["weight"], p["reps"]) for p in info["performance"] if p["exercise"] == BENCH],
                         [(60, 8), (62.5, 6)])
        week = self.call("GET", "/review/week").json()
        self.assertGreaterEqual(week["sessions"], 1)
        self.assertEqual(week["exercises"][BENCH]["sets"], 2)
        strength = {s["exercise"]: s for s in self.call("GET", "/strength").json()}
        self.assertEqual([(s["weight"], s["reps"]) for s in strength[BENCH]["last_sets"]], [(60, 8), (62.5, 6)])
        self.assertIsNone(strength[BENCH]["next_target"])
        report = self.call("GET", f"/sessions/{session['id']}/report").json()
        self.assertEqual(report["status"], "pending")
        self.assertEqual(report["review"]["status"], "queued")
        self.assertEqual(report["revision"], info["current_revision"])


if __name__ == "__main__":
    unittest.main()
