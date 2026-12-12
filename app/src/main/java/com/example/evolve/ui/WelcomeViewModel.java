package com.example.evolve.ui;

import android.app.Application;

import androidx.annotation.NonNull;
import androidx.lifecycle.AndroidViewModel;
import androidx.lifecycle.MutableLiveData;
import androidx.lifecycle.SavedStateHandle;

import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.example.evolve.data.Prefs;

import java.util.Map;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 邀请只发一次；旋转保留进行中的请求，口令草稿只留在内存中。 */
public final class WelcomeViewModel extends AndroidViewModel {
    final MutableLiveData<Integer> updates = new MutableLiveData<>(0);
    final SavedStateHandle saved;
    String server;
    String name = "";
    String code = "";
    String token = "";
    String error;
    boolean login;
    boolean advanced;
    boolean busy;
    boolean completed;
    private boolean active = true;
    private Call<?> pending;

    public WelcomeViewModel(@NonNull Application application, SavedStateHandle state) {
        super(application);
        saved = state;
        server = Prefs.serverUrl(application);
        advanced = ApiClient.baseUrl(server) == null;
        if (Boolean.TRUE.equals(saved.get("joining"))) {
            login = true;
            error = "上次加入可能已经完成。请联系管理员恢复访问口令，再登录原账号；不要反复使用邀请码创建账号。";
            saved.set("joining", false);
        }
    }

    void mode(boolean value) {
        if (busy) return;
        login = value;
        error = null;
        publish();
    }

    void submit() {
        if (busy || !active) return;
        String base = ApiClient.baseUrl(server);
        if (base == null) { advanced = true; fail("请填写有效的 Evolve 服务器地址"); return; }
        String credential = token.trim();
        if (login && credential.isEmpty()) { fail("请输入原账号的访问口令"); return; }
        if (!login && (name.trim().isEmpty() || code.trim().isEmpty())) {
            fail("请填写邀请码和你的名字"); return;
        }
        if (!login && name.trim().length() > 20) { fail("名字最多填写 20 个字"); return; }
        final String admissionId;
        try {
            admissionId = login ? null : Prefs.admissionIdentity(getApplication());
        } catch (IllegalStateException failure) {
            fail(failure.getMessage());
            return;
        }
        final String submittedServer = server.trim();
        busy = true;
        error = null;
        publish();
        if (login) {
            Call<Map<String, String>> call = ApiClient.build(base, credential).profile();
            pending = call;
            call.enqueue(new Callback<Map<String, String>>() {
                @Override public void onResponse(Call<Map<String, String>> call, Response<Map<String, String>> response) {
                    if (!active) return;
                    if (!response.isSuccessful()) { fail(ApiCallback.errorMessage(response)); return; }
                    if (response.body() == null) { fail("服务器没有返回账号信息，请检查地址后重试"); return; }
                    accept(submittedServer, credential, response.body().isEmpty());
                }
                @Override public void onFailure(Call<Map<String, String>> call, Throwable error) {
                    if (active && !call.isCanceled()) fail("连接失败，原登录信息未更改。请检查网络和服务器地址后重试。");
                }
            });
        } else {
            saved.set("joining", true);
            Call<Models.JoinResult> call = ApiClient.build(base, "").join(new Models.JoinRequest(code.trim(), name.trim(), admissionId));
            pending = call;
            call.enqueue(new Callback<Models.JoinResult>() {
                @Override public void onResponse(Call<Models.JoinResult> call, Response<Models.JoinResult> response) {
                    if (!active) return;
                    if (!response.isSuccessful()) { fail(ApiCallback.errorMessage(response)); return; }
                    Models.JoinResult result = response.body();
                    if (result == null || result.token == null || result.token.trim().isEmpty()) {
                        fail("未收到访问口令，请联系管理员确认账号是否已创建"); return;
                    }
                    accept(submittedServer, result.token.trim(), true);
                }
                @Override public void onFailure(Call<Models.JoinResult> call, Throwable error) {
                    if (active && !call.isCanceled()) fail("连接中断，加入可能已经完成。请先联系管理员确认并恢复口令，避免重复创建账号。");
                }
            });
        }
    }

    private void accept(String address, String credential, boolean guide) {
        if (!AccountSession.accept(getApplication(), address, credential, guide)) {
            login = true;
            token = credential;
            fail("账号已验证，但本机保存失败。请妥善保存访问口令，再点登录重试。");
            return;
        }
        saved.set("joining", false);
        busy = false;
        completed = true;
        publish();
    }

    private void fail(String message) {
        saved.set("joining", false);
        busy = false;
        error = message;
        publish();
    }

    private void publish() { updates.setValue(updates.getValue() + 1); }

    @Override protected void onCleared() {
        active = false;
        if (pending != null) pending.cancel();
    }
}
