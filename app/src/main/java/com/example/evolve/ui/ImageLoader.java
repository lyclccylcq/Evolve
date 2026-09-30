package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.LruCache;
import android.widget.ImageView;

import androidx.annotation.NonNull;

import com.example.evolve.data.ApiClient;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 从后端加载动作示意图，内存里缓存最近看过的。图片不大（约 70KB），不需要额外的图片库。 */
final class ImageLoader {
    private static final LruCache<String, Bitmap> CACHE = new LruCache<String, Bitmap>(24 * 1024 * 1024) {
        @Override
        protected int sizeOf(String key, Bitmap value) {
            return value.getByteCount();
        }
    };

    private ImageLoader() {}

    static void load(Context context, String path, ImageView target) {
        target.setTag(path);
        Bitmap cached = CACHE.get(path);
        if (cached != null) {
            target.setImageBitmap(cached);
            return;
        }
        target.setImageDrawable(null);
        ApiClient.get(context).exerciseImage(path).enqueue(new Callback<ResponseBody>() {
            @Override
            public void onResponse(@NonNull Call<ResponseBody> call, @NonNull Response<ResponseBody> resp) {
                try (ResponseBody body = resp.body()) {
                    if (!resp.isSuccessful() || body == null) return;
                    Bitmap bitmap = BitmapFactory.decodeStream(body.byteStream());
                    if (bitmap == null) return;
                    CACHE.put(path, bitmap);
                    // 列表复用时可能已经换成别的图片了
                    if (path.equals(target.getTag())) target.setImageBitmap(bitmap);
                } catch (Exception ignored) {
                    // 图片加载失败时保持空白，文字说明仍然可用
                }
            }

            @Override
            public void onFailure(@NonNull Call<ResponseBody> call, @NonNull Throwable t) {
                // 同上
            }
        });
    }

    static Bitmap cached(String path) {
        return CACHE.get(path);
    }
}
