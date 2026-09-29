package com.example.evolve.data;

import com.google.gson.annotations.SerializedName;

import java.util.ArrayList;
import java.util.List;

/** 与后端 JSON 对应的数据类。字段名由 Gson 自动转换成 snake_case。 */
public final class Models {
    private Models() {}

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
        public List<SetLog> sets = new ArrayList<>();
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
        public List<SessionExercise> exercises = new ArrayList<>();

        public boolean isActive() {
            return "active".equals(status);
        }
    }

    public static class NextDay {
        public int index;
        public String name;
    }

    public static class Today {
        public Session session;
        public boolean hasProgram;
        public NextDay nextDay;
    }

    public static class ProgramExercise {
        public String name;
        public int sets;
        public String reps;
        public double weight;
        public String notes;
    }

    public static class ProgramDay {
        public String name;
        public String focus;
        public List<ProgramExercise> exercises = new ArrayList<>();
    }

    public static class Program {
        public long id;
        public String name;
        public String description;
        public List<ProgramDay> days = new ArrayList<>();
    }

    public static class ProgramResponse {
        public Program program;
        public Integer nextDayIndex;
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

    public static class ChatReply {
        public String reply;
        public boolean changed;
    }

    public static class Ok {
        public boolean ok;
    }

    public static class Lift {
        public String exercise;
        public double oneRm;
        @SerializedName("estimated_1rm")
        public double estimated1rm;
        @SerializedName("manual_1rm")
        public Double manual1rm;
        public double bestWeight;
        public int bestReps;
        public String bestDate;
        public String lastDate;
        public int sessions;
        public String note;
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

    public static class Stats {
        public String period;
        public int offset;
        public String title;
        public String subtitle;
        public Integer currentIndex;
        public List<Bucket> buckets = new ArrayList<>();
        public StatsTotals totals;
        public List<Session> sessions = new ArrayList<>();
    }

    // ---------- 请求体 ----------

    public static class LiftRequest {
        public final String exercise;
        public final double oneRm;
        public final String note;

        public LiftRequest(String exercise, double oneRm, String note) {
            this.exercise = exercise;
            this.oneRm = oneRm;
            this.note = note;
        }
    }

    public static class SetRequest {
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

        public FinishRequest(String notes) {
            this.notes = notes;
        }
    }

    public static class MealRequest {
        public String date;
        public String meal;
        public String description;
        public double calories;
        public double proteinG;
        public double carbsG;
        public double fatG;
    }

    public static class ChatRequest {
        public final String message;

        public ChatRequest(String message) {
            this.message = message;
        }
    }
}
