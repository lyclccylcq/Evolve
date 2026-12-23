package com.example.evolve.data;

import java.util.List;
import java.util.Map;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.Header;
import retrofit2.http.Headers;
import retrofit2.http.POST;
import retrofit2.http.PUT;
import retrofit2.http.Path;
import retrofit2.http.Query;
import retrofit2.http.Streaming;
import retrofit2.http.Tag;

public interface Api {
    @GET("today")
    Call<Models.Today> today();

    @POST("today/start")
    Call<Models.Session> startToday(@Query("plan_revision") String planRevision);

    @GET("program")
    Call<Models.ProgramResponse> program();

    @GET("program/history")
    Call<List<Models.PlanVersion>> planHistory();

    @POST("program/undo")
    Call<Models.PlanUndo> undoPlan(@Body Map<String, String> revision);

    @GET("program")
    Call<Models.ProgramResponse> programMonth(@Query("month") String month);

    @GET("days/{date}/plan")
    Call<Models.PlanDetail> dayPlan(@Path("date") String date);

    @PUT("days/{date}/plan")
    Call<Models.PlanDetail> saveDayPlan(@Path("date") String date, @Body Models.PlanChange change);

    @POST("days/{date}/plan/suggestion")
    Call<Models.ProgramDay> suggestDayPlan(@Path("date") String date, @Body Models.DaySuggestion request);

    @GET("program/days/{index}")
    Call<Models.PlanDetail> weeklySlot(@Path("index") int index);

    @PUT("program/days/{index}")
    Call<Models.PlanDetail> saveWeeklySlot(@Path("index") int index, @Body Models.PlanChange change);

    @GET("sessions")
    Call<List<Models.Session>> sessions(@Query("limit") int limit);

    @POST("sessions/{id}/finish")
    Call<Models.Session> finishSession(@Path("id") long id, @Body Models.FinishRequest body);

    @GET("sessions/{id}")
    Call<Models.Session> session(@Path("id") long sessionId);

    @GET("sessions/{id}/report")
    Call<Models.Report> report(@Path("id") long sessionId);

    /** 没有报告时开始生成；force=true 重新生成 */
    @POST("sessions/{id}/report")
    Call<Models.Report> createReport(@Path("id") long sessionId, @Query("force") boolean force);

    @GET("coach/review")
    Call<Models.CoachReviewState> coachReview();

    @GET("coach/review/{id}")
    Call<Models.CoachReviewState> coachReviewJob(@Path("id") long id);

    @PUT("coach/review/settings")
    Call<Models.CoachReviewState> setCoachReviewSettings(@Body Models.CoachReviewSettingsRequest body);

    @POST("coach/review")
    Call<Models.CoachReviewState> requestCoachReview();

    @POST("coach/review/{id}/{action}")
    Call<Models.CoachReviewState> coachReviewAction(@Path("id") long id, @Path("action") String action);

    @GET("reports")
    Call<List<Models.Report>> reports(@Query("limit") int limit);

    @DELETE("sessions/{id}")
    Call<Models.Ok> deleteSession(@Path("id") long id);

    @POST("exercises/{id}/sets")
    Call<Models.Session> logSet(@Path("id") long exerciseId, @Body Models.SetRequest body);

    @DELETE("sets/{id}")
    Call<Models.Session> deleteSet(@Path("id") long setId);

    @DELETE("exercises/{id}")
    Call<Models.Session> removeExercise(@Path("id") long exerciseId);

    @GET("personal")
    Call<Models.Personal> personal();

    @PUT("personal/name")
    Call<Models.Personal> rename(@Body Map<String, String> name);

    @POST("personal/check-in")
    Call<Models.Personal> checkIn(@Body Map<String, String> empty);

    @PUT("personal/appearance")
    Call<Models.Personal> equip(@Body Map<String, String> selection);

    @GET("profile")
    Call<Map<String, String>> profile();

    @PUT("profile")
    Call<Map<String, String>> updateProfile(@Body Map<String, String> patch);

    @GET("strength")
    Call<List<Models.Strength>> strength();

    @PUT("strength")
    Call<List<Models.Strength>> setStrength(@Body Models.StrengthRequest body);

    @DELETE("strength")
    Call<List<Models.Strength>> deleteStrength(@Query("exercise") String exercise);

    @GET("equipment")
    Call<Models.Equipment> equipment();

    @PUT("equipment")
    Call<Models.Equipment> setEquipment(@Body Models.EquipmentRequest body);

    @GET("stats")
    Call<Models.Stats> stats(@Query("period") String period, @Query("offset") int offset);

    /** 训练容量排名：周／月含未训练账号，日榜按实际记录；period: day / week / month */
    @GET("leaderboard")
    Call<Models.Leaderboard> leaderboard(@Query("period") String period, @Query("offset") int offset);

    /** 训练打卡图：近一年每天的训练情况 */
    @GET("stats/activity")
    Call<Models.Activity> activity();

    @GET("ai/config")
    Call<Models.AiConfigStatus> aiConfig();

    @POST("ai/config/test")
    Call<Models.AiConfigTest> testAiConfig(@Body Models.AiConfigRequest body);

    @PUT("ai/config")
    Call<Models.AiConfigStatus> saveAiConfig(@Body Models.AiConfigRequest body);

    @DELETE("ai/config")
    Call<Models.AiConfigStatus> deleteAiConfig();

    @GET("stats/diet")
    Call<Models.DietStats> dietStats(@Query("period") String period, @Query("offset") int offset);

    /** scope: sessions / meals / chat / plans / strength / profile / all */
    @DELETE("data/{scope}")
    Call<Models.Ok> resetData(@Path("scope") String scope);

    @GET("exercise-guide")
    Call<Models.ExerciseGuide> exerciseGuide(@Query("name") String name, @Query("refresh") boolean refresh);

    /** path 形如 "Barbell_Bench_Press_-_Medium_Grip/0" */
    @GET("exercise-images/{path}")
    Call<ResponseBody> exerciseImage(@Path(value = "path", encoded = true) String path);

    /** 用邀请码新建账号，返回口令（不需要口令） */
    @POST("join")
    Call<Models.JoinResult> join(@Body Models.JoinRequest body);

    @GET("app/latest")
    Call<Models.AppUpdate> appLatest();

    @Streaming
    @Headers("Accept-Encoding: identity")
    @GET("app/download")
    Call<ResponseBody> downloadApp(@Header("Range") String range);

    @GET("diet")
    Call<Models.Diet> diet(@Query("date") String date);

    @POST("diet/photo/estimate")
    Call<Models.MealPhotoEstimate> estimateMealPhoto(@Body Models.PhotoChatRequest body);

    @POST("meals/confirm")
    Call<Models.Meal> confirmMeal(@Body Models.MealRequest body);

    @POST("meals")
    Call<Models.Meal> addMeal(@Body Models.MealRequest body);

    @DELETE("meals/{id}")
    Call<Models.Ok> deleteMeal(@Path("id") long id);

    @POST("chat/{thread}/tasks")
    Call<Models.ChatTask> queueChat(@Path("thread") String thread, @Header("Request-Id") String key,
                                    @Body Models.ChatRequest body);

    @POST("chat/{thread}/tasks/photo")
    Call<Models.ChatTask> queuePhoto(@Path("thread") String thread, @Header("Request-Id") String key,
                                     @Body Models.PhotoChatRequest body);

    @GET("ai/tasks")
    Call<List<Models.ChatTask>> tasks(@Query("thread") String thread);

    @POST("ai/tasks/{key}/{action}")
    Call<Models.ChatTask> controlTask(@Path("key") String key, @Path("action") String action,
                                      @Header("Request-Id") String controlId);

    @GET("chat/{thread}")
    Call<List<Models.ChatMessage>> chatHistory(@Path("thread") String thread);

    @POST("chat/{thread}")
    Call<Models.ChatReply> chat(@Path("thread") String thread, @Body Models.ChatRequest body,
                                @Tag ChatStream.Listener progress);

    @POST("chat/{thread}/photo")
    Call<Models.ChatReply> chatPhoto(@Path("thread") String thread, @Body Models.PhotoChatRequest body,
                                     @Tag ChatStream.Listener progress);

    @DELETE("chat/{thread}")
    Call<Models.Ok> clearChat(@Path("thread") String thread);
}
