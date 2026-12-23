package com.example.evolve.data;

import com.google.gson.annotations.SerializedName;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** 与后端 JSON 对应的数据类。字段名由 Gson 自动转换成 snake_case。 */
public final class Models {
    private Models() {}

    public static class Personal {
        public String name;
        public String avatarId;
        public String titleId;
        public String equippedTitleId;
        public String activeTitleId;
        public List<TitleSeries> titleSeries = new ArrayList<>();
        public GoalPlan goalPlan;
        public String pinnedTitleId;
        public boolean autoWeight;
        public double totalWeightKg;
        public String today;
        public int todayIndex;
        public boolean[] week;
        public int totalDays;
        public int streak;
        public List<PersonalTitle> titles = new ArrayList<>();
        public List<PersonalTitle> weightTitles = new ArrayList<>();

        public boolean checkedIn() {
            return week[todayIndex];
        }

        public PersonalTitle currentTitle() {
            if (activeTitleId != null) return findTitle(activeTitleId);
            // 1.34 及以前只有签到列表和 title_id。
            return findTitle(equippedTitleId == null ? titleId : equippedTitleId);
        }

        public PersonalTitle findTitle(String id) {
            if (id == null) return null;
            if (titles != null) for (PersonalTitle title : titles) {
                if (title != null && id.equals(title.id)) return title;
            }
            if (weightTitles != null) for (PersonalTitle title : weightTitles) {
                if (title != null && id.equals(title.id)) return title;
            }
            if (titleSeries != null) for (TitleSeries series : titleSeries) {
                if (series == null || series.titles == null) continue;
                for (PersonalTitle title : series.titles) {
                    if (title != null && id.equals(title.id)) return title;
                }
            }
            return null;
        }

        public TitleSeries series(String id) {
            for (TitleSeries group : titleSeries) if (group.id.equals(id)) return group;
            return null;
        }

        public String activeSeries() {
            PersonalTitle active = currentTitle();
            for (TitleSeries group : titleSeries) if (group.titles.contains(active)) return group.id;
            return active.isWeight() ? "weight" : "days";
        }

        public boolean unlocked(PersonalTitle title) {
            if (title.condition != null) return title.available;
            return title.isWeight() ? totalWeightKg >= title.kg : totalDays >= title.days;
        }

        public PersonalTitle nextTitle() {
            for (PersonalTitle title : titles) {
                if (title.days > totalDays) return title;
            }
            return null;
        }

        public boolean isComplete() {
            if (week == null || week.length != 7 || todayIndex < 0 || todayIndex >= 7
                    || Format.isBlank(today) || Format.isBlank(name) || totalDays < 0
                    || !Double.isFinite(totalWeightKg) || totalWeightKg < 0
                    || titles == null || titles.isEmpty() || weightTitles == null
                    || (!weightTitles.isEmpty() && Format.isBlank(equippedTitleId))
                    || !validTitles(titles, false) || !validTitles(weightTitles, true)) return false;
            if (titleSeries == null) return false;
            for (TitleSeries group : titleSeries) {
                if (group == null || Format.isBlank(group.id) || Format.isBlank(group.name)
                        || group.titles == null || group.titles.isEmpty()) return false;
                for (PersonalTitle item : group.titles) {
                    if (item == null || Format.isBlank(item.id) || Format.isBlank(item.name)
                            || Format.isBlank(item.condition)) return false;
                }
            }
            PersonalTitle current = currentTitle();
            return current != null && unlocked(current);
        }

        private static boolean validTitles(List<PersonalTitle> items, boolean weight) {
            int previous = -1;
            for (PersonalTitle title : items) {
                if (title == null || Format.isBlank(title.id) || Format.isBlank(title.name)
                        || (weight ? title.kg <= 0 : title.kg != 0)) return false;
                int threshold = weight ? title.kg : title.days;
                if (threshold <= previous) return false;
                previous = threshold;
            }
            return true;
        }
    }

    public static class PersonalTitle {
        public String id;
        public String name;
        public int days;
        public int kg;
        public String condition;
        public boolean available;

        public boolean isWeight() { return kg > 0; }
    }

    public static class TitleSeries {
        public String id, name, metric, goal, rule;
        public int progress;
        public List<PersonalTitle> titles = new ArrayList<>();
    }

    public static class GoalPlan {
        public String mode, state, summary, progress, deadline, note;
        public String weeks, exercise, reps, targetKg;
        public String lastWeight, nextUpdate, reminder;
        public int age;
        public double heightCm, currentKg;
        public boolean updateDue, hasProgram, reviewEnabled;
    }

    public static class SetLog {
        public long id;
        public double weight;
        public int reps;
        public Double rpe;
    }

    public static class SessionExercise {
        public long id;
        public String name;
        public int targetSets;
        public String targetReps;
        public double targetWeight;
        public int restSec;
        public String notes;
        /** warmup 热身 / strength 力量 / core 核心 / cardio 有氧 */
        public String kind = "strength";
        /** template 按周计划；adopted 用了按规则采用的下次目标；edited 之后改过目标；空：教练或手动安排。旧服务器没有这个字段 */
        public String targetSource;
        public List<SetLog> sets = new ArrayList<>();

        public boolean isAdoptedTarget() {
            return "adopted".equals(targetSource);
        }
    }

    public static class Session {
        public long id;
        public String date;
        public String title;
        public String status;
        public String notes;
        /** AI 估算的消耗热量，训练完成后才有 */
        public Double calories;
        public int minutes;
        public int stretchMinutes;
        public int plannedStretchMinutes;
        /** 训练报告：none / pending / ready / failed */
        public String reportStatus;
        public List<SessionExercise> exercises = new ArrayList<>();

        public boolean isActive() {
            return "active".equals(status);
        }
    }

    public static class DayActivity {
        public boolean cancelled;
        /** 只属于月历中这个具体日期的安排摘要。 */
        public ProgramDay plan;
        public List<SessionBrief> sessions = new ArrayList<>();

        public boolean trained() {
            for (SessionBrief s : sessions) if ("done".equals(s.status)) return true;
            return false;
        }
    }

    /** 周计划里的一天，附带这天实际的训练 */
    public static class PlanDay extends DayActivity {
        public boolean custom;
        public int index;
        public String weekday;
        public String date;
        public String name;
        /** strength 力量日 / cardio 有氧日 / rest 休息日 */
        public String type;
        public String focus;
        public boolean isToday;

        public boolean isRest() {
            return "rest".equals(type);
        }

        public boolean isCardio() {
            return "cardio".equals(type);
        }
    }

    public static class SessionBrief {
        public String title;
        public String status;
    }

    public static class Today {
        public String goalReminder;
        /** 进行中的训练（不管哪天开始的），没有的话是最近刚完成的那次 */
        public Session session;
        public boolean hasProgram;
        public PlanDay planDay;
        public List<PlanDay> week = new ArrayList<>();
        public List<String> planConflicts = new ArrayList<>();
        public String planRevision;
        public List<String> equipmentConflicts = new ArrayList<>();
        /** 服务器按设备时区算的今天 */
        public String date;
        public boolean cancelled;
        public String cancelReason;
    }

    public static class ProgramExercise {
        public String name;
        public String kind;
        public int restSec;
        public int sets;
        public String reps;
        public double weight;
        public String notes;
    }

    public static class ProgramDay {
        public String name;
        public String type;
        public String focus;
        public List<ProgramExercise> exercises = new ArrayList<>();
    }

    public static class PlanDetail {
        public String date;
        public Integer index;
        public String revision;
        public ProgramDay day;
        public boolean custom;
        public boolean cancelled;
        public String sessionStatus;
        public int stretchMinutes;
        public int estimatedMinutes;
        public List<String> equipmentConflicts = new ArrayList<>();
        public ProgramDay equipmentSuggestion;
    }

    public static class PlanChange {
        public final String revision;
        public final ProgramDay day;

        public PlanChange(String revision, ProgramDay day) {
            this.revision = revision;
            this.day = day;
        }
    }

    public static class DaySuggestion {
        public final String revision;
        public final String message;

        public DaySuggestion(String revision, String message) {
            this.revision = revision;
            this.message = message;
        }
    }

    public static class Program {
        public long id;
        public String name;
        public String description;
        public List<ProgramDay> days = new ArrayList<>();
    }

    public static class PlanVersion {
        public String revision, time, source, label, details;
    }

    public static class PlanUndo {
        public boolean changed;
        public String message;
    }

    public static class ProgramResponse {
        public Program program;
        public Integer todayIndex;
        public List<PlanDay> week = new ArrayList<>();
        /** 仅月历请求返回。空表表示本月没有记录，null 表示旧服务端只提供本周状态。 */
        public Map<String, DayActivity> monthActivity;
    }

    public static class PlannedMeal {
        public String name;
        public String time;
        public String foods;
        public Double calories;
    }

    public static class DietPlan {
        public double calories;
        public double proteinG;
        public double carbsG;
        public double fatG;
        public List<PlannedMeal> meals = new ArrayList<>();
        public String notes;
    }

    public static class Meal {
        public long id;
        public String date;
        public String meal;
        public String description;
        public double calories;
        public double proteinG;
        public double carbsG;
        public double fatG;
    }

    public static class Totals {
        public double calories;
        public double proteinG;
        public double carbsG;
        public double fatG;
    }

    public static class Diet {
        public String date;
        public DietPlan plan;
        public List<Meal> meals = new ArrayList<>();
        public Totals totals;
    }

    public static class ChatMessage {
        public long id;
        public String role;
        public String content;

        public ChatMessage() {}

        public ChatMessage(String role, String content) {
            this.role = role;
            this.content = content;
        }
    }

    public static class ChatTask {
        public String requestId, thread, message, state, stage, detail, code, day;
        public boolean photo;
        public int position, attempt;
        public long elapsedMs;
        public ChatReply result;
    }

    public static class ChatReply {
        public String reply;
        /** 服务器核对过、确实保存了的修改 */
        public boolean changed;
        /** completed / partial / failed / read_only / clarify */
        public String executionStatus;
        /** 本次对话中断原因。可能与最初的计划校验错误不同。 */
        public String diagnosis;
        public List<ActionReceipt> actions = new ArrayList<>();
    }

    /** 教练这一轮每一步修改的结果，由服务器回读核对 */
    public static class ActionReceipt {
        public String tool;
        public String summary;
        public String date;
        /** verified / noop / failed / unexecuted */
        public String status;
        public String reasonCode;
        public String detail;
        /** 数据库里确实有变化（包括没完全按要求写对的） */
        public boolean changed;
        /** 结果不确定，需要在 App 里核对 */
        public boolean uncertain;
    }

    public static class Ok {
        public boolean ok;
    }

    public static class Report {
        public long sessionId;
        /** none / pending / ready / failed / outdated（训练完成后又补记了内容） */
        public String status;
        public String content;
        public String createdAt;
        public String date;
        public String title;
        public String details;
        public Long coachJobId;
        public CoachReview review;
    }

    public static class CoachReviewState {
        public boolean enabled;
        public boolean autoApply;
        public CoachReview latest;
        public List<String> conflicts = new ArrayList<>();
        public String nextReviewDate;
    }

    public static class CoachReview {
        public long id;
        public String status;
        public String trigger;
        public String decision;
        public String reason;
        public String summary;
        public String attention;
        public String error;
        public List<String> changes = new ArrayList<>();
        public boolean isCurrent;
        public boolean canApply;
        public boolean canUndo;
    }

    public static class CoachReviewSettingsRequest {
        public final boolean enabled;
        public final boolean autoApply;
        public CoachReviewSettingsRequest(boolean enabled, boolean autoApply) {
            this.enabled = enabled;
            this.autoApply = autoApply;
        }
    }

    /** 某个动作 / 器械的当前工作重量 */
    public static class Strength {
        public String exercise;
        public double weight;
        public int reps;
        public Double prevWeight;
        public Integer prevReps;
        /** session：训练后自动更新；manual：手动录入 */
        public String source;
        public String date;
        public String note;
        @SerializedName("estimated_1rm")
        public double estimated1rm;
        @SerializedName("best_1rm")
        public double best1rm;
        /** 最近一次完成的训练里这个动作每组的实际表现（按记录同步，旧服务器没有） */
        public String lastSessionDate;
        public List<SetLog> lastSets = new ArrayList<>();
        /** 按规则采用的下次目标，没有时为 null */
        public NextTarget nextTarget;
    }

    /** 服务端按固定规则、根据实际记录采用的下次目标重量，只用于之后新建的训练 */
    public static class NextTarget {
        public double weight;
        public double previousWeight;
        public String createdAt;
        public String ruleText;
    }

    public static class EquipmentItem {
        public String id;
        public String name;
        public boolean selected;
    }

    public static class EquipmentCategory {
        public String name;
        public List<EquipmentItem> items = new ArrayList<>();
    }

    public static class EquipmentPreset {
        public String name;
        public List<String> ids = new ArrayList<>();
    }

    public static class Equipment {
        public List<EquipmentCategory> categories = new ArrayList<>();
        public List<EquipmentPreset> presets = new ArrayList<>();
        public List<String> selected = new ArrayList<>();
    }

    public static class Bucket {
        public String label;
        public int sessions;
        public int sets;
        public double volume;
        public double calories;
        public int minutes;
    }

    public static class StatsTotals {
        public int sessions;
        public int sets;
        public double volume;
        public double calories;
        public int minutes;
    }

    public static class MuscleStat {
        public String name;
        /** 这段时间的组数：主要发力肌群计 1 组、辅助计 0.5 组 */
        public double sets;
        /** 折算成每周平均组数 */
        public double weeklySets;
        public double volume;
    }

    public static class Leaderboard {
        public String period;
        public int offset;
        public String title;
        public String subtitle;
        public String start;
        public String end;
        public String timezone;
        public int participants;
        public Integer myRank;
        public Integer previousRank;
        public List<LeaderboardEntry> entries = new ArrayList<>();
    }

    public static class LeaderboardEntry {
        public String avatarId;
        public String titleId;
        public String title;
        public int rank;
        public String name;
        public double volume;
        public int sets;
        public int sessions;
        public boolean isMe;
    }

    public static class Stats {
        public String period;
        public int offset;
        public String title;
        public String subtitle;
        public Integer currentIndex;
        public List<Bucket> buckets = new ArrayList<>();
        public StatsTotals totals;
        public double weeks;
        public List<MuscleStat> muscles = new ArrayList<>();
        public List<Session> sessions = new ArrayList<>();
        /** 肌群图画男体还是女体："male" / "female" */
        public String body;
    }

    /** 训练打卡图：近一年（从 start 那个周一到 end 今天）每个练过的日子 */
    public static class Activity {
        public String start;
        public String end;
        public List<ActivityDay> days = new ArrayList<>();
        public int trainedDays;
        public int streakWeeks;
    }

    public static class ActivityDay {
        public String date;
        public int sessions;
        public int minutes;
        public int sets;
        public double volume;
        public List<Long> sessionIds = new ArrayList<>();
        /** 1–4，按自己练过的日子里时长的四分位 */
        public int level;
    }

    /** 基础代谢；资料不够时 value 为空，missing 列出缺的项目。daily = 基础代谢 × 活动系数，不训练时一天的消耗 */
    public static class Bmr {
        public Double value;
        public String method;
        public List<String> missing = new ArrayList<>();
        public double activityFactor;
        public Double daily;
    }

    /** 饮食统计的一段：只算有饮食记录的天；gap = 日常消耗 + 训练消耗 − 摄入（逐天相加），没有基础代谢时为空 */
    public static class DietBucket {
        public String label;
        public int days;
        public double calories;
        public double proteinG;
        public double carbsG;
        public double fatG;
        public double burned;
        public Double gap;
    }

    public static class DietTotals extends DietBucket {
        public int elapsedDays;
    }

    public static class DietDay {
        public String date;
        public int meals;
        public double calories;
        public double burned;
        public Double gap;
        public boolean isToday;
    }

    public static class DietStats {
        public String period;
        public int offset;
        public String title;
        public String subtitle;
        public Integer currentIndex;
        public Bmr bmr;
        public Totals plan;
        public List<DietBucket> buckets = new ArrayList<>();
        public DietTotals totals;
        public List<DietDay> days = new ArrayList<>();
        public List<Meal> meals = new ArrayList<>();
    }

    /** 动作指导：中文做法 + 真人示意图（images 是 "<数据集动作 id>/<序号>"，0 起始姿势、1 结束姿势） */
    public static class ExerciseGuide {
        public String name;
        public String sourceName;
        public List<String> images = new ArrayList<>();
        public String imageNote;
        public String muscles;
        public String setup;
        public List<String> steps = new ArrayList<>();
        public List<String> keyPoints = new ArrayList<>();
        public List<String> mistakes = new ArrayList<>();
        public String breathing;
    }

    /** Public AI status deliberately has no API-key field. */
    public static class AiConfigStatus {
        public String diagnosis;
        public boolean configured;
        public boolean available;
        public boolean apiKeySaved;
        public String baseUrl;
        public String model;
        public String protocol;
        public boolean vision;
        public String message;
    }

    /** Transient request only: never store in preferences, Bundle, disk or logs. */
    public static class AiConfigRequest {
        public String baseUrl;
        public String model;
        public String protocol;
        public String apiKey;
        public boolean vision;
        public AiConfigRequest(String baseUrl, String model, String protocol, String apiKey, boolean vision) {
            this.baseUrl = baseUrl; this.model = model; this.protocol = protocol;
            this.apiKey = apiKey; this.vision = vision;
        }
    }

    public static class AiConfigTest {
        public boolean ok;
        public boolean vision;
        public String message;
    }

    /** 服务器上最新的 App 版本；version_code 为 0 表示还没有上传过 */
    public static class AppUpdate {
        public int versionCode;
        public String versionName;
        public String notes;
        public long size;
        public String sha256;
    }

    public static class JoinResult {
        public String token;
    }

    // ---------- 请求体 ----------

    public static class JoinRequest {
        public final String code;
        public final String name;

        public final String clientId;

        public JoinRequest(String code, String name, String clientId) {
            this.code = code;
            this.name = name;
            this.clientId = clientId;
        }
    }

    public static class StrengthRequest {
        public final String exercise;
        public final double weight;
        public final int reps;

        public StrengthRequest(String exercise, double weight, int reps) {
            this.exercise = exercise;
            this.weight = weight;
            this.reps = reps;
        }
    }

    public static class EquipmentRequest {
        public final List<String> ids;

        public EquipmentRequest(List<String> ids) {
            this.ids = ids;
        }
    }

    public static class SetRequest {
        public final String requestId = java.util.UUID.randomUUID().toString();
        public final double weight;
        public final int reps;
        public final Double rpe;

        public SetRequest(double weight, int reps, Double rpe) {
            this.weight = weight;
            this.reps = reps;
            this.rpe = rpe;
        }
    }

    public static class FinishRequest {
        public final String notes;
        public final Integer stretchMinutes;

        public FinishRequest(String notes) {
            this(notes, null);
        }

        public FinishRequest(String notes, Integer stretchMinutes) {
            this.notes = notes;
            this.stretchMinutes = stretchMinutes;
        }
    }

    public static class MealRequest {
        public String requestId;
        public String date;
        public String meal;
        public String description;
        public double calories;
        public double proteinG;
        public double carbsG;
        public double fatG;
    }

    public static class FoodEstimate {
        public String name;
        public double grams;
        @SerializedName("calories_per_100g") public double caloriesPer100g;
        @SerializedName("protein_per_100g") public double proteinPer100g;
        @SerializedName("carbs_per_100g") public double carbsPer100g;
        @SerializedName("fat_per_100g") public double fatPer100g;
    }

    public static class MealPhotoEstimate {
        public List<FoodEstimate> foods = new ArrayList<>();
        public String notes;
        public boolean estimated;
    }

    public static class PhotoChatRequest {
        public final String message;
        public final String imageBase64;

        public PhotoChatRequest(String message, String imageBase64) {
            this.message = message;
            this.imageBase64 = imageBase64;
        }
    }

    public static class ChatRequest {
        public final String message;

        public ChatRequest(String message) {
            this.message = message;
        }
    }
}
