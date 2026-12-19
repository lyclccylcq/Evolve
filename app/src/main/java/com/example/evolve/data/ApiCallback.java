package com.example.evolve.data;

import android.app.Activity;
import android.content.Context;
import android.view.View;
import android.widget.Toast;

import androidx.fragment.app.Fragment;

import com.google.gson.JsonElement;
import com.google.gson.JsonParser;

import java.lang.ref.WeakReference;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 页面已销毁时丢弃结果；出错时默认弹 Toast 显示后端返回的 detail。 */
public abstract class ApiCallback<T> implements Callback<T> {
    private final Fragment fragment;
    private final Activity activity;
    private final WeakReference<View> boundView;
    private final String account;

    protected ApiCallback(Fragment fragment) {
        this.fragment = fragment;
        this.activity = null;
        // 同一个 Fragment 可先后拥有多个 View，旧回调不能操作重建后的界面。
        this.boundView = new WeakReference<>(fragment.getView());
        this.account = ApiClient.accountKey(fragment.requireContext());
    }

    protected ApiCallback(Activity activity) {
        this.fragment = null;
        this.activity = activity;
        this.boundView = null;
        this.account = ApiClient.accountKey(activity);
    }

    public abstract void onSuccess(T body);

    /** 无论成功失败都会先调用，用来收起加载状态。 */
    public void onFinally() {}

    public void onError(String message) {
        Toast.makeText(context(), message, Toast.LENGTH_LONG).show();
    }

    protected Context context() {
        return fragment != null ? fragment.requireContext() : activity;
    }

    private boolean alive() {
        Activity owner = fragment != null ? fragment.getActivity() : activity;
        if (fragment != null) {
            View current = fragment.getView();
            if (!fragment.isAdded() || current == null || current != boundView.get()) return false;
        }
        return owner != null && !owner.isFinishing() && !owner.isDestroyed()
                && account.equals(ApiClient.accountKey(owner));
    }

    @Override
    public final void onResponse(Call<T> call, Response<T> response) {
        if (!alive() || (call != null && call.isCanceled())) return;
        onFinally();
        if (response.isSuccessful()) {
            onSuccess(response.body());
        } else {
            onError(errorMessage(response));
        }
    }

    @Override
    public final void onFailure(Call<T> call, Throwable t) {
        if (!alive() || call.isCanceled()) return;
        onFinally();
        onError("连接服务器失败：" + t.getMessage());
    }

    public static String errorMessage(Response<?> response) {
        if (response.code() == 401) return "访问口令无效，请检查原口令，或联系管理员重置后重新登录";
        try (ResponseBody body = response.errorBody()) {
            if (body != null) {
                JsonElement detail = JsonParser.parseString(body.string()).getAsJsonObject().get("detail");
                if (detail != null && detail.isJsonPrimitive()) return detail.getAsString();
            }
        } catch (Exception ignored) {
            // 不是 JSON，使用下面的通用提示
        }
        return "服务器错误 " + response.code();
    }
}
