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
import androidx.lifecycle.Lifecycle;
import androidx.lifecycle.LifecycleEventObserver;

import com.example.evolve.BuildConfig;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.DialogDownloadBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.io.File;
import java.util.Locale;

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
    private static UpdateDownload active;

    private Updater() {}

    private static File dir(Context context) {
        File dir = new File(context.getCacheDir(), DIR);
        //noinspection ResultOfMethodCallIgnored
        dir.mkdirs();
        return dir;
    }

    /** 已安装版本和旧格式临时文件不再使用。新版本断点保留到手动继续下载。 */
    public static void cleanup(Context context) {
        File[] files = new File(context.getCacheDir(), DIR).listFiles();
        if (files == null) return;
        for (File file : files) {
            if (UpdateDownload.obsolete(file.getName(), BuildConfig.VERSION_CODE)) {
                //noinspection ResultOfMethodCallIgnored
                file.delete();
            }
        }
    }

    // ---------- 检查 ----------

    /** 打开 App 时静默检查，有新版本才弹窗 */
    static void checkOnLaunch(AppCompatActivity activity) {
        if (checkedThisLaunch || !ApiClient.hasServer(activity)) return;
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
        UpdateDownload job;
        try {
            job = new UpdateDownload(dir(activity), u.versionCode, u.size, u.sha256,
                    ApiClient.updates(activity)::downloadApp, 1000);
        } catch (IllegalArgumentException invalid) {
            Toast.makeText(activity, invalid.getMessage(), Toast.LENGTH_LONG).show();
            return;
        }
        String size = Format.num(Math.round(u.size / 1024.0 / 1024.0 * 10) / 10.0) + " MB";
        boolean resume = job.downloaded() > 0 && job.downloaded() < u.size;
        String action = job.target.exists() || job.downloaded() == u.size ? "校验并安装" : resume ? "继续下载" : "更新";
        new MaterialAlertDialogBuilder(activity)
                .setTitle("发现新版本 " + u.versionName)
                .setMessage((Format.isBlank(u.notes) ? "" : u.notes + "\n\n") + "当前 " + BuildConfig.VERSION_NAME
                        + " · 安装包 " + size + (resume ? "\n上次已下载 " + (int) (100.0 * job.downloaded() / u.size) + "%" : ""))
                .setNegativeButton("稍后", null)
                .setPositiveButton(action, (d, which) -> download(activity, u, job))
                .show();
    }

    private static void download(AppCompatActivity activity, Models.AppUpdate update, UpdateDownload job) {
        if (active != null) {
            Toast.makeText(activity, "已有下载正在进行", Toast.LENGTH_SHORT).show();
            return;
        }
        active = job;
        DialogDownloadBinding b = DialogDownloadBinding.inflate(activity.getLayoutInflater());
        AlertDialog dialog = new MaterialAlertDialogBuilder(activity)
                .setTitle("正在更新 " + update.versionName)
                .setView(b.getRoot())
                .setCancelable(false)
                .setNegativeButton("暂停", (d, which) -> {
                    job.pause();
                    Toast.makeText(activity, "已暂停，可在「检查更新」中继续", Toast.LENGTH_SHORT).show();
                }).show();

        Handler main = new Handler(Looper.getMainLooper());
        Runnable render = new Runnable() {
            @Override public void run() {
                if (active != job || job.isPaused() || !alive(activity)) return;
                long done = job.downloaded();
                int percent = (int) (100.0 * done / job.total);
                b.progress.setProgressCompat(percent, true);
                b.percent.setText(String.format(Locale.US, "%d%%", percent));
                b.size.setText(String.format(Locale.US, "%.2f / %.2f MB", done / 1048576.0, job.total / 1048576.0));
                b.status.setText(job.status());
                main.postDelayed(this, 500);
            }
        };
        LifecycleEventObserver owner = (source, event) -> {
            if (event == Lifecycle.Event.ON_DESTROY) {
                job.pause();
                main.removeCallbacks(render);
                dialog.dismiss();
            }
        };
        activity.getLifecycle().addObserver(owner);
        render.run();
        new Thread(() -> {
            String error = job.run();
            main.post(() -> {
                main.removeCallbacks(render);
                activity.getLifecycle().removeObserver(owner);
                if (active == job) active = null;
                if (!alive(activity)) return;
                dialog.dismiss();
                if (job.isPaused()) return;
                if (error == null) {
                    install(activity, job.target);
                } else {
                    new MaterialAlertDialogBuilder(activity)
                            .setTitle("更新未完成")
                            .setMessage(error)
                            .setNegativeButton("稍后", null)
                            .setPositiveButton("重新检查", (d, which) -> checkManually(activity))
                            .show();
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
}
