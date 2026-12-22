package com.example.evolve.data;

import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

/** 新增的力量事实 / 下次目标字段能解析；旧服务器不带这些字段时照常可用 */
public class ModelsJsonTest {
    @Test public void activeSeriesUsesServerEligibilityAndKeepsOlderFallback() {
        Models.Personal data = GSON.fromJson("{\"name\":\"测试\",\"title_id\":\"rookie\","
                + "\"equipped_title_id\":\"rookie\",\"active_title_id\":\"back_500\","
                + "\"today\":\"2026-12-20\",\"week\":[false,false,false,false,false,false,false],"
                + "\"titles\":[{\"id\":\"rookie\",\"name\":\"初来乍到\"}],"
                + "\"title_series\":[{\"id\":\"back\",\"name\":\"背部\",\"titles\":["
                + "{\"id\":\"back_500\",\"name\":\"鬼背\",\"condition\":\"背部累计 500 组\",\"available\":true}]}],"
                + "\"goal_plan\":{\"mode\":\"strength\",\"target_kg\":\"50\",\"update_due\":true,"
                + "\"next_update\":\"2027-01-02\",\"review_enabled\":true}}", Models.Personal.class);
        assertTrue(data.isComplete());
        assertEquals("back", data.activeSeries());
        assertEquals("鬼背", data.currentTitle().name);
        assertEquals("50", data.goalPlan.targetKg);
        assertTrue(data.goalPlan.updateDue);
        assertTrue(data.goalPlan.reviewEnabled);
        assertEquals("2027-01-02", data.goalPlan.nextUpdate);
        data.currentTitle().available = false;
        assertFalse(data.isComplete());
        data.activeTitleId = null;
        assertTrue(data.isComplete());
        assertEquals("days", data.activeSeries());
        assertEquals("鬼背", GSON.fromJson("{\"title\":\"鬼背\"}", Models.LeaderboardEntry.class).title);
        assertNull(GSON.fromJson("{}", Models.LeaderboardEntry.class).title);
        assertEquals("登记", GSON.fromJson("{\"goal_reminder\":\"登记\"}", Models.Today.class).goalReminder);
    }

    @Test public void personalCalendarUsesTheServerDayAndUnlocksWithoutAutoEquipping() {
        Models.Personal data = GSON.fromJson("{\"name\":\"测试\",\"avatar_id\":\"wolf\",\"title_id\":\"rookie\","
                + "\"today\":\"2026-12-20\",\"today_index\":6,\"total_days\":1,\"streak\":1,"
                + "\"week\":[false,false,false,false,false,false,true],"
                + "\"titles\":[{\"id\":\"rookie\",\"name\":\"初来乍到\",\"days\":0},"
                + "{\"id\":\"first\",\"name\":\"迈出第一步\",\"days\":1},"
                + "{\"id\":\"spark\",\"name\":\"三日火花\",\"days\":3}]}", Models.Personal.class);
        assertTrue(data.isComplete());
        assertEquals("wolf", data.avatarId);
        assertTrue(data.weightTitles.isEmpty());
        assertNull(data.equippedTitleId);
        assertTrue(data.checkedIn());
        assertEquals("rookie", data.currentTitle().id);
        assertEquals("spark", data.nextTitle().id);
        data.totalDays = 3;
        assertNull(data.nextTitle());
        data.todayIndex = 0;
        assertFalse(data.checkedIn());
        data.todayIndex = 7;
        assertFalse(data.isComplete());
        assertFalse(GSON.fromJson("{}", Models.Personal.class).isComplete());
    }

    @Test public void actualTitleSpansBothSeriesButCheckInStillHasItsOwnProgress() {
        Models.Personal data = GSON.fromJson("{\"name\":\"测试\",\"title_id\":\"rookie\","
                + "\"today\":\"2026-12-20\",\"week\":[false,false,false,false,false,false,false],"
                + "\"titles\":[{\"id\":\"rookie\",\"name\":\"初来乍到\"},{\"id\":\"first\",\"name\":\"第一步\",\"days\":1}],"
                + "\"weight_titles\":[{\"id\":\"weight_1t\",\"name\":\"一吨新秀\",\"kg\":1000}],"
                + "\"equipped_title_id\":\"weight_1t\",\"auto_weight\":true,\"total_weight_kg\":1000}",
                Models.Personal.class);
        assertTrue(data.isComplete());
        assertTrue(data.autoWeight);
        assertEquals("rookie", data.titleId);
        assertTrue(data.currentTitle().isWeight());
        assertEquals("一吨新秀", data.currentTitle().name);
        assertEquals("first", data.nextTitle().id);
        data.totalWeightKg = 999.99;
        assertFalse(data.isComplete());
        data.equippedTitleId = "rookie";
        assertTrue(data.isComplete());
        data.equippedTitleId = "unknown";
        assertFalse(data.isComplete());
        data.equippedTitleId = "rookie";
        data.weightTitles.get(0).kg = 0;
        assertFalse(data.isComplete());
        data.weightTitles = null;
        assertFalse(data.isComplete());
    }

    @Test public void venuePreviewAndStretchTimingAreOptionalAndSeparateFromThePlan() {
        Models.PlanDetail data = GSON.fromJson("{\"equipment_conflicts\":[\"腿举机\"],"
                + "\"equipment_suggestion\":{\"name\":\"下肢\"},\"stretch_minutes\":5,\"estimated_minutes\":36}",
                Models.PlanDetail.class);
        assertEquals("腿举机", data.equipmentConflicts.get(0));
        assertEquals("下肢", data.equipmentSuggestion.name);
        assertEquals(5, data.stretchMinutes);
        assertEquals(36, data.estimatedMinutes);
        assertTrue(GSON.fromJson("{}", Models.Today.class).equipmentConflicts.isEmpty());
        assertEquals("{}", GSON.toJson(new Models.FinishRequest(null)));
        assertEquals("{\"stretch_minutes\":4}", GSON.toJson(new Models.FinishRequest(null, 4)));
        assertEquals(5, GSON.fromJson("{\"planned_stretch_minutes\":5}", Models.Session.class).plannedStretchMinutes);
    }

    // 和 ApiClient 一样的命名规则
    private static final Gson GSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
            .create();

    @Test
    public void leaderboardParsesOwnRankAndFractionalVolume() {
        Models.Leaderboard board = GSON.fromJson(
                "{\"period\":\"week\",\"offset\":0,\"start\":\"2026-12-07\",\"end\":\"2026-12-13\","
                        + "\"participants\":2,\"my_rank\":1,\"entries\":[{\"rank\":1,\"name\":\"测试\","
                        + "\"volume\":30.75,\"sets\":1,\"sessions\":1,\"is_me\":true}]}",
                Models.Leaderboard.class);
        assertEquals(Integer.valueOf(1), board.myRank);
        assertEquals(30.75, board.entries.get(0).volume, 0);
        assertTrue(board.entries.get(0).isMe);
        assertEquals("2026-12-07", board.start);
        Models.Leaderboard empty = GSON.fromJson("{\"period\":\"day\",\"my_rank\":null,\"entries\":[]}",
                Models.Leaderboard.class);
        assertNull(empty.myRank);
        assertTrue(empty.entries.isEmpty());
        assertNull(board.entries.get(0).avatarId);
        Models.Leaderboard current = GSON.fromJson(
                "{\"previous_rank\":3,\"entries\":[{\"avatar_id\":\"frog\",\"title_id\":\"back_500\",\"title\":\"鬼背\"}]}",
                Models.Leaderboard.class);
        assertEquals(Integer.valueOf(3), current.previousRank);
        assertEquals("frog", current.entries.get(0).avatarId);
        assertEquals("back_500", current.entries.get(0).titleId);
        assertEquals("鬼背", current.entries.get(0).title);
    }

    @Test public void shortReportAndHostReviewFieldsParse() {
        Models.Report report = GSON.fromJson("{\"status\":\"ready\",\"content\":\"简报\",\"details\":\"事实明细\","
                + "\"coach_job_id\":7,\"review\":{\"id\":7,\"status\":\"ready\","
                + "\"decision\":\"confirmation_required\",\"is_current\":true,\"can_apply\":true,\"can_undo\":false,"
                + "\"changes\":[\"周一下次目标\"]}}", Models.Report.class);
        assertEquals("事实明细", report.details);
        assertEquals(Long.valueOf(7), report.coachJobId);
        assertTrue(report.review.canApply);
        assertTrue(report.review.isCurrent);
        assertFalse(report.review.canUndo);
        assertEquals(1, report.review.changes.size());
    }

    @Test public void oldReportHasNoInventedReviewActions() {
        Models.Report report = GSON.fromJson("{\"status\":\"ready\",\"content\":\"旧报告\"}", Models.Report.class);
        assertEquals("旧报告", report.content);
        assertNull(report.details);
        assertNull(report.review);
        assertNull(report.coachJobId);
        Models.Today today = GSON.fromJson("{\"has_program\":true}", Models.Today.class);
        assertTrue(today.planConflicts.isEmpty());
    }

    @Test public void reviewSettingsAndStaleProposalUseServerNames() {
        Models.CoachReviewState state = GSON.fromJson("{\"enabled\":true,\"auto_apply\":false,"
                + "\"conflicts\":[\"器材不可用\"],\"latest\":{\"id\":9,\"status\":\"ready\","
                + "\"decision\":\"confirmation_required\",\"is_current\":false,\"can_apply\":false}}", Models.CoachReviewState.class);
        assertTrue(state.enabled);
        assertFalse(state.autoApply);
        assertFalse(state.latest.canApply);
        assertFalse(state.latest.isCurrent);
        assertEquals(1, state.conflicts.size());
        assertEquals("{\"enabled\":true,\"auto_apply\":false}",
                GSON.toJson(new Models.CoachReviewSettingsRequest(true, false)));
    }

    @Test
    public void strengthWithFactsAndTarget() {
        String json = "{\"exercise\":\"杠铃卧推\",\"weight\":60,\"reps\":8,\"source\":\"session\",\"date\":\"2026-10-30\","
                + "\"estimated_1rm\":76,\"best_1rm\":76,\"last_session_date\":\"2026-10-30\","
                + "\"last_sets\":[{\"weight\":60,\"reps\":8,\"rpe\":7},{\"weight\":60,\"reps\":8,\"rpe\":null}],"
                + "\"next_target\":{\"weight\":61.5,\"previous_weight\":60,\"rule_text\":\"规则\","
                + "\"created_at\":\"2026-10-30T11:00:00+11:00\"}}";
        Models.Strength s = GSON.fromJson(json, Models.Strength.class);
        assertEquals("2026-10-30", s.lastSessionDate);
        assertEquals(2, s.lastSets.size());
        assertEquals(7.0, s.lastSets.get(0).rpe, 0);
        assertNull(s.lastSets.get(1).rpe);
        assertEquals(61.5, s.nextTarget.weight, 0);
        assertEquals(60, s.nextTarget.previousWeight, 0);
        assertEquals("规则", s.nextTarget.ruleText);
        assertEquals(76, s.best1rm, 0);
    }

    @Test
    public void oldServerStrengthStillParses() {
        Models.Strength s = GSON.fromJson(
                "{\"exercise\":\"深蹲\",\"weight\":80,\"reps\":5,\"source\":\"manual\",\"date\":\"2026-10-01\"}",
                Models.Strength.class);
        assertTrue(s.lastSets.isEmpty());
        assertNull(s.nextTarget);
        assertNull(s.lastSessionDate);
    }

    @Test
    public void adoptedTargetSource() {
        Models.SessionExercise adopted = GSON.fromJson(
                "{\"id\":1,\"name\":\"杠铃卧推\",\"target_sets\":3,\"target_reps\":\"8\",\"target_weight\":61.5,"
                        + "\"target_source\":\"adopted\",\"sets\":[]}",
                Models.SessionExercise.class);
        assertTrue(adopted.isAdoptedTarget());
        assertEquals(61.5, adopted.targetWeight, 0);
        Models.SessionExercise legacy = GSON.fromJson(
                "{\"id\":2,\"name\":\"深蹲\",\"target_sets\":3,\"target_reps\":\"5\",\"target_weight\":80}",
                Models.SessionExercise.class);
        assertFalse(legacy.isAdoptedTarget());
        assertTrue(legacy.sets.isEmpty());
    }
    @Test public void personalAiStatusContainsNoKeyButKeepsPublicCapabilities() {
        Models.AiConfigStatus status = GSON.fromJson("{\"configured\":true,\"available\":true,\"api_key_saved\":true,\"base_url\":\"https://api.example.com/v1/\",\"model\":\"personal-model\",\"protocol\":\"chat_completions\",\"vision\":true}", Models.AiConfigStatus.class);
        assertTrue(status.configured); assertTrue(status.apiKeySaved); assertTrue(status.available); assertTrue(status.vision);
        assertEquals("chat_completions", status.protocol);
        assertFalse(GSON.toJson(status).contains("\"api_key\":"));
    }

    @Test public void aiKeyIsOnlyOnTransientRequestAndCanBeOmittedForRetention() {
        Models.AiConfigRequest request = new Models.AiConfigRequest("https://api.example.com/v1/", "model", "responses", null, false);
        assertFalse(GSON.toJson(request).contains("api_key"));
        request.apiKey = "synthetic-key";
        assertTrue(GSON.toJson(request).contains("\"api_key\":\"synthetic-key\""));
    }

    @org.junit.Test public void joinRequestCarriesStableAdmissionIdentity() {
        com.google.gson.Gson gson = new com.google.gson.GsonBuilder()
                .setFieldNamingPolicy(com.google.gson.FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES).create();
        String id = "0bb32113-47b6-431d-a9de-4f21ca471011";
        com.google.gson.JsonObject json = gson.toJsonTree(new Models.JoinRequest("ABCD-EFGH", "demo", id)).getAsJsonObject();
        org.junit.Assert.assertEquals(id, json.get("client_id").getAsString());
        org.junit.Assert.assertEquals("ABCD-EFGH", json.get("code").getAsString());
        org.junit.Assert.assertEquals(3, json.size());
    }
}
