package com.example.evolve.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;

import java.io.IOException;
import java.util.Collections;

import okhttp3.Request;
import okio.Buffer;
import retrofit2.Call;

/** Builds real Retrofit requests without enqueueing or sending them. */
public class ApiContractTest {
    private final Api api = ApiClient.build("https://fixture.invalid/fitness/api/", "");
    private static final String DAY = "2026-12-18";

    private static Request assertRoute(String method, String path, Call<?> call) {
        Request request = call.request();
        assertEquals(method, request.method());
        assertEquals("/fitness/api/" + path, request.url().encodedPath());
        return request;
    }

    @Test public void queueAndSetIdentitiesSurviveNetworkReplay() throws Exception {
        String key = java.util.UUID.randomUUID().toString();
        Request task = assertRoute("POST", "chat/coach/tasks", api.queueChat("coach", key, new Models.ChatRequest("test")));
        assertEquals(key, task.header("Request-Id"));
        assertEquals("test", body(task).get("message").getAsString());
        assertRoute("POST", "chat/coach/tasks/photo", api.queuePhoto("coach", key, new Models.PhotoChatRequest("", "photo")));
        assertRoute("GET", "ai/tasks", api.tasks("coach"));
        assertRoute("POST", "ai/tasks/" + key + "/resume", api.controlTask(key, "resume", key));
        Models.SetRequest set = new Models.SetRequest(10, 12, null);
        assertEquals(set.requestId, body(api.logSet(1, set).request()).get("request_id").getAsString());
        assertEquals(set.requestId, body(api.logSet(1, set).request()).get("request_id").getAsString());
        assertFalse(set.requestId.equals(new Models.SetRequest(10,12,null).requestId));
    }

    @Test public void planHistoryAndResumeUseVersionAndByteOffset() throws Exception {
        assertRoute("GET", "program/history", api.planHistory());
        JsonObject undo = body(assertRoute("POST", "program/undo",
                api.undoPlan(Collections.singletonMap("revision", "fixture"))));
        assertEquals(1, undo.size());
        assertEquals("fixture", undo.get("revision").getAsString());
        Request full = assertRoute("GET", "app/download", api.downloadApp(null));
        assertEquals(null, full.header("Range"));
        assertEquals("identity", full.header("Accept-Encoding"));
        assertEquals("bytes=1234-", api.downloadApp("bytes=1234-").request().header("Range"));
    }

    private static JsonObject body(Request request) throws IOException {
        Buffer buffer = new Buffer();
        request.body().writeTo(buffer);
        return JsonParser.parseString(buffer.readUtf8()).getAsJsonObject();
    }

    @Test public void renameOnlySendsTheDisplayNameForTheCurrentAccount() throws Exception {
        JsonObject data = body(assertRoute("PUT", "personal/name",
                api.rename(Collections.singletonMap("name", "小风 🏋"))));
        assertEquals(1, data.size());
        assertEquals("小风 🏋", data.get("name").getAsString());
    }

    @Test public void personalPreferencesAndCheckInsAreSeparateFromTrainingProfile() throws Exception {
        assertRoute("GET", "personal", api.personal());
        assertEquals(0, body(assertRoute("POST", "personal/check-in",
                api.checkIn(Collections.emptyMap()))).size());
        JsonObject avatar = body(assertRoute("PUT", "personal/appearance",
                api.equip(Collections.singletonMap("avatar_id", "panda"))));
        assertEquals(1, avatar.size());
        assertEquals("panda", avatar.get("avatar_id").getAsString());
        JsonObject title = body(api.equip(Collections.singletonMap("title_id", "first")).request());
        assertEquals(1, title.size());
        assertEquals("first", title.get("title_id").getAsString());
    }

    @Test public void singleDayAndWeeklyTemplateUseSeparateReadAndWriteRoutes() throws Exception {
        String single = "days/" + DAY + "/plan";
        Models.ProgramDay day = new Models.ProgramDay();
        day.name = "背";
        Models.PlanChange edit = new Models.PlanChange("fixture", day);
        assertRoute("GET", single, api.dayPlan(DAY));
        assertRoute("GET", "program/days/4", api.weeklySlot(4));
        JsonObject saved = body(assertRoute("PUT", single, api.saveDayPlan(DAY, edit)));
        assertEquals("fixture", saved.get("revision").getAsString());
        assertEquals(day.name, saved.getAsJsonObject("day").get("name").getAsString());
        assertEquals(saved, body(assertRoute("PUT", "program/days/4", api.saveWeeklySlot(4, edit))));
        assertRoute("POST", single + "/suggestion", api.suggestDayPlan(DAY, new Models.DaySuggestion("fixture", "test")));
        assertEquals("fixture", assertRoute("POST", "today/start", api.startToday("fixture"))
                .url().queryParameter("plan_revision"));
    }

    @Test public void doesNotAddExtraStretchTimeToNewPlans() throws Exception {
        JsonObject current = body(assertRoute("POST", "sessions/7/finish",
                api.finishSession(7, new Models.FinishRequest(null, null))));
        assertFalse(current.has("stretch_minutes"));
        JsonObject legacy = body(api.finishSession(7, new Models.FinishRequest("test", 4)).request());
        assertEquals(4, legacy.get("stretch_minutes").getAsInt());
    }

    @Test public void keepsTheMealReceiptOnlyOnTheExplicitConfirmationRoute() throws Exception {
        Models.MealRequest meal = new Models.MealRequest();
        meal.date = DAY;
        meal.proteinG = 23.5;
        assertFalse(body(assertRoute("POST", "meals", api.addMeal(meal))).has("request_id"));
        meal.requestId = "fixture-request-128";
        JsonObject saved = body(assertRoute("POST", "meals/confirm", api.confirmMeal(meal)));
        assertEquals(meal.requestId, saved.get("request_id").getAsString());
        assertEquals(meal.proteinG, saved.get("protein_g").getAsDouble(), 0);
    }

    @Test public void independentReadsKeepTheirDatePeriodAndEncodedGuidePath() {
        assertEquals(DAY, assertRoute("GET", "diet", api.diet(DAY)).url().queryParameter("date"));
        assertEquals("2026-12", assertRoute("GET", "program", api.programMonth("2026-12"))
                .url().queryParameter("month"));
        assertEquals("-2", assertRoute("GET", "stats", api.stats("month", -2)).url().queryParameter("offset"));
        assertEquals("week", assertRoute("GET", "stats/diet", api.dietStats("week", 0)).url().queryParameter("period"));
        assertRoute("GET", "exercise-images/example/1", api.exerciseImage("example/1"));
    }
}
