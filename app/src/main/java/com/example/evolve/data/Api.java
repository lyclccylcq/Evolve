package com.example.evolve.data;

import java.util.List;
import java.util.Map;

import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.POST;
import retrofit2.http.PUT;
import retrofit2.http.Path;
import retrofit2.http.Query;

public interface Api {
    @GET("today")
    Call<Models.Today> today();

    @POST("today/start")
    Call<Models.Session> startToday();

    @GET("program")
    Call<Models.ProgramResponse> program();

    @GET("sessions")
    Call<List<Models.Session>> sessions(@Query("limit") int limit);

    @POST("sessions/{id}/finish")
    Call<Models.Session> finishSession(@Path("id") long id, @Body Models.FinishRequest body);

    @DELETE("sessions/{id}")
    Call<Models.Ok> deleteSession(@Path("id") long id);

    @POST("exercises/{id}/sets")
    Call<Models.Session> logSet(@Path("id") long exerciseId, @Body Models.SetRequest body);

    @DELETE("sets/{id}")
    Call<Models.Session> deleteSet(@Path("id") long setId);

    @DELETE("exercises/{id}")
    Call<Models.Session> removeExercise(@Path("id") long exerciseId);

    @GET("profile")
    Call<Map<String, String>> profile();

    @PUT("profile")
    Call<Map<String, String>> updateProfile(@Body Map<String, String> patch);

    @GET("lifts")
    Call<List<Models.Lift>> lifts();

    @PUT("lifts")
    Call<List<Models.Lift>> setLift(@Body Models.LiftRequest body);

    @DELETE("lifts")
    Call<List<Models.Lift>> deleteLift(@Query("exercise") String exercise);

    @GET("stats")
    Call<Models.Stats> stats(@Query("period") String period, @Query("offset") int offset);

    /** scope: sessions / meals / chat / plans / lifts / profile / all */
    @DELETE("data/{scope}")
    Call<Models.Ok> resetData(@Path("scope") String scope);

    @GET("diet")
    Call<Models.Diet> diet(@Query("date") String date);

    @POST("meals")
    Call<Models.Meal> addMeal(@Body Models.MealRequest body);

    @DELETE("meals/{id}")
    Call<Models.Ok> deleteMeal(@Path("id") long id);

    @GET("chat/{thread}")
    Call<List<Models.ChatMessage>> chatHistory(@Path("thread") String thread);

    @POST("chat/{thread}")
    Call<Models.ChatReply> chat(@Path("thread") String thread, @Body Models.ChatRequest body);

    @DELETE("chat/{thread}")
    Call<Models.Ok> clearChat(@Path("thread") String thread);
}
