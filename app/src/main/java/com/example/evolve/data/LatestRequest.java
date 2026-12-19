package com.example.evolve.data;

import androidx.annotation.MainThread;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/**
 * 一个刷新目标只接收最后一次读取的结果。每个独立区域持有各自的实例。
 * 仅供主线程上的 Retrofit 异步读取使用。保存、提交、重试写入不经过这里。
 */
@MainThread
public final class LatestRequest {
    private Call<?> current;

    public <T> void enqueue(Call<T> call, Callback<T> callback) {
        cancel();
        current = call;
        call.enqueue(new Callback<T>() {
            private boolean take() {
                // cancel 后已排队的回调仍可能到达。先释放再交给页面，允许其立即发起下一次读取。
                if (current != call) return false;
                current = null;
                return !call.isCanceled();
            }

            @Override public void onResponse(Call<T> source, Response<T> response) {
                if (take()) {
                    callback.onResponse(source, response);
                } else if (response.errorBody() != null) {
                    response.errorBody().close();
                }
            }

            @Override public void onFailure(Call<T> source, Throwable error) {
                if (take()) callback.onFailure(source, error);
            }
        });
    }

    /** 返回是否中断了读取，便于写入后按需重新获取其余页面信息。 */
    public boolean cancel() {
        Call<?> old = current;
        current = null;
        if (old == null) return false;
        old.cancel();
        return true;
    }
}
