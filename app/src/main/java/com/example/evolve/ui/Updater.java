package com.example.evolve.ui;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.FileProvider;

import com.example.evolve.BuildConfig;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.DialogDownloadBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.util.Locale;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/**
 * App 内更新：检查服务器上的新版本 → 下载并校验 → 调起系统安装界面。
 * 下载的安装包放在 cache/updates/，装好新版本后下次启动会自动删除。
 */
public final class Updater {
    private static final String DIR = "updates";
    private static final String APK_MIME = "application/vnd.android.package-archive";

    /** 等用户在系统设置里允许「安装未知应用」后，回到 App 继续安装 */
    private static File pendingApk;
    /** 每次启动只自动提示一次 */
    private static boolean checkedThisLaunch;

    private Updater() {}

    private static File dir(Context context) {
        File dir = new File(context.getCacheDir(), DIR);
        //noinspection ResultOfMethodCallIgnored
        dir.mkdirs();
        return dir;
    }

    private static File apkFile(Context context, int versionCode) {
        return new File(dir(context), "Evolve-" + versionCode + ".apk");
    }

    /** 删除已经安装过的（版本号不比当前新的）安装包和没下完的临时文件 */
    public static void cleanup(Context context) {
        File[] files = new File(context.getCacheDir(), DIR).listFiles();
        if (files == null) return;
        for (File f : files) {
            if (f.getName().endsWith(".part") || versionOf(f.getName()) <= BuildConfig.VERSION_CODE) {
                //noinspection ResultOfMethodCallIgnored
                f.delete();
            }
        }
    }

    private static int versionOf(String fileName) {
        try {
            return Integer.parseInt(fileName.replaceAll("\\D", ""));
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    // ---------- 检查 ----------

    /** 打开 App 时静默检查，有新版本才弹窗 */
    static void checkOnLaunch(AppCompatActivity activity) {
        if (checkedThisLaunch || !ApiClient.isConfigured(activity)) return;
        checkedThisLaunch = true;
        ApiClient.get(activity).appLatest().enqueue(new Callback<Models.AppUpdate>() {
            @Override
            public void onResponse(@NonNull Call<Models.AppUpdate> call, @NonNull Response<Models.AppUpdate> resp) {
                Models.AppUpdate u = resp.body();
                if (resp.isSuccessful() && u != null && u.versionCode > BuildConfig.VERSION_CODE && alive(activity)) {
                    showUpdate(activity, u);
                }
            }

            @Override
            public void onFailure(@NonNull Call<Models.AppUpdate> call, @NonNull Throwable t) {
                // 静默检查失败不打扰用户
            }
        });
    }

    /** 设置页里手动检查 */
    static void checkManually(AppCompatActivity activity) {
        ApiClient.get(activity).appLatest().enqueue(new ApiCallback<Models.AppUpdate>(activity) {
            @Override
            public void onSuccess(Models.AppUpdate u) {
                if (u != null && u.versionCode > BuildConfig.VERSION_CODE) {
                    showUpdate(activity, u);
                } else {
                    Toast.makeText(activity, "已经是最新版本 " + BuildConfig.VERSION_NAME, Toast.LENGTH_SHORT).show();
                }
            }
        });
    }

    private static void showUpdate(AppCompatActivity activity, Models.AppUpdate u) {
        String size = Format.num(Math.round(u.size / 1024.0 / 1024.0 * 10) / 10.0) + " MB";
        new MaterialAlertDialogBuilder(activity)
                .setTitle("发现新版本 " + u.versionName)
                .setMessage((Format.isBlank(u.notes) ? "" : u.notes + "\n\n") + "当前 " + BuildConfig.VERSION_NAME
                        + " · 安装包 " + size)
                .setNegativeButton("稍后", null)
                .setPositiveButton("更新", (d, which) -> {
                    File apk = apkFile(activity, u.versionCode);
                    // 之前下载过且完整的，直接安装
                    if (apk.exists() && u.sha256 != null && u.sha256.equalsIgnoreCase(sha256(apk))) {
                        install(activity, apk);
                    } else {
                        download(activity, u);
                    }
                })
                .show();
    }

    // ---------- 下载 ----------

    private static void download(AppCompatActivity activity, Models.AppUpdate u) {
        DialogDownloadBinding b = DialogDownloadBinding.inflate(activity.getLayoutInflater());
        Call<ResponseBody> call = ApiClient.get(activity).downloadApp();
        AlertDialog dialog = new MaterialAlertDialogBuilder(activity)
                .setTitle("正在下载 " + u.versionName)
                .setView(b.getRoot())
                .setCancelable(false)
                .setNegativeButton("取消", (d, which) -> call.cancel())
                .show();

        File target = apkFile(activity, u.versionCode);
        File part = new File(target.getPath() + ".part");
        Handler main = new Handler(Looper.getMainLooper());

        new Thread(() -> {
            String error = null;
            try {
                Response<ResponseBody> resp = call.execute();
                ResponseBody body = resp.body();
                if (!resp.isSuccessful() || body == null) throw new IOException("服务器返回 " + resp.code());
                long total = body.contentLength() > 0 ? body.contentLength() : u.size;
                MessageDigest digest = MessageDigest.getInstance("SHA-256");
                try (InputStream in = body.byteStream(); OutputStream out = new FileOutputStream(part)) {
                    byte[] buf = new byte[64 * 1024];
                    long done = 0;
                    int lastPercent = -1;
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        out.write(buf, 0, n);
                        digest.update(buf, 0, n);
                        done += n;
                        int percent = total > 0 ? (int) (done * 100 / total) : 0;
                        if (percent != lastPercent) {
                            lastPercent = percent;
                            String status = String.format(Locale.US, "%.1f / %.1f MB",
                                    done / 1048576.0, total / 1048576.0);
                            main.post(() -> {
                                b.progress.setProgressCompat(percent, true);
                                b.status.setText(status);
                            });
                        }
                    }
                }
                if (u.sha256 != null && !u.sha256.equalsIgnoreCase(hex(digest.digest()))) {
                    throw new IOException("安装包校验失败，请重试");
                }
                if (!part.renameTo(target)) throw new IOException("保存安装包失败");
            } catch (Exception e) {
                //noinspection ResultOfMethodCallIgnored
                part.delete();
                error = "下载失败：" + e.getMessage();
            }
            String finalError = error;
            main.post(() -> {
                if (!alive(activity)) return;
                dialog.dismiss();
                if (call.isCanceled()) return;
                if (finalError != null) {
                    Toast.makeText(activity, finalError, Toast.LENGTH_LONG).show();
                } else {
                    install(activity, target);
                }
            });
        }, "evolve-update").start();
    }

    // ---------- 安装 ----------

    private static void install(Activity activity, File apk) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && !activity.getPackageManager().canRequestPackageInstalls()) {
            pendingApk = apk;
            new MaterialAlertDialogBuilder(activity)
                    .setTitle("允许安装更新")
                    .setMessage("第一次更新需要允许 Evolve「安装未知应用」。打开开关后返回 App，会自动继续安装。")
                    .setNegativeButton("取消", (d, which) -> pendingApk = null)
                    .setPositiveButton("去设置", (d, which) -> activity.startActivity(new Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + activity.getPackageName()))))
                    .show();
            return;
        }
        pendingApk = null;
        Uri uri = FileProvider.getUriForFile(activity, activity.getPackageName() + ".updates", apk);
        activity.startActivity(new Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, APK_MIME)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    /** 从「安装未知应用」设置页回来后继续安装 */
    static void resumePendingInstall(Activity activity) {
        if (pendingApk == null || !pendingApk.exists()) return;
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O || activity.getPackageManager().canRequestPackageInstalls()) {
            install(activity, pendingApk);
        }
    }

    // ---------- 工具 ----------

    private static boolean alive(Activity activity) {
        return !activity.isFinishing() && !activity.isDestroyed();
    }

    private static String sha256(File file) {
        try (InputStream in = new FileInputStream(file)) {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[64 * 1024];
            int n;
            while ((n = in.read(buf)) != -1) digest.update(buf, 0, n);
            return hex(digest.digest());
        } catch (Exception e) {
            return "";
        }
    }

    private static String hex(byte[] bytes) {
        StringBuilder sb = new StringBuilder();
        for (byte x : bytes) sb.append(String.format("%02x", x));
        return sb.toString();
    }
}
