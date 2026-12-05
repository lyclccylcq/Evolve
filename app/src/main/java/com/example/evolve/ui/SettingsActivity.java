package com.example.evolve.ui;

import android.content.res.ColorStateList;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.Toast;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.app.AppCompatDelegate;
import androidx.core.content.ContextCompat;

import com.example.evolve.BuildConfig;
import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.ActivitySettingsBinding;
import com.example.evolve.databinding.DialogJoinBinding;
import com.example.evolve.databinding.ItemMenuRowBinding;
import com.example.evolve.timer.BackgroundAccess;
import com.example.evolve.timer.FloatingTimer;
import com.example.evolve.timer.RestAlarm;
import com.example.evolve.timer.TimerService;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.util.Calendar;

/** 设置：服务器、训练计时（悬浮窗）、外观（日间 / 夜间）、数据管理。 */
public class SettingsActivity extends AppCompatActivity {
    /** 数据管理：标题、说明、删除范围 */
    private static final String[][] RESETS = {
            {"删除所有训练记录", "每一组的记录和训练中的对话", "sessions"},
            {"删除所有饮食记录", "所有已记录的餐食", "meals"},
            {"清空所有对话", "教练和训练中的聊天记录", "chat"},
            {"删除训练规划和饮食计划", "之后可以让教练重新制定", "plans"},
            {"删除所有力量数据", "下次完成训练后会重新生成", "strength"},
            {"删除身体资料和器材", "身体数据、体重记录和已选器材", "profile"},
            {"全部重置", "删除以上所有数据，回到刚安装时的状态", "all"},
    };

    private ActivitySettingsBinding b;
    private ItemMenuRowBinding lockRow;
    private ItemMenuRowBinding backgroundRow;
    private ItemMenuRowBinding exactAlarmRow;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        b = ActivitySettingsBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());

        b.urlInput.setText(Prefs.serverUrl(this));
        b.tokenInput.setText(Prefs.token(this));
        b.testButton.setOnClickListener(v -> test());
        b.joinButton.setOnClickListener(v -> showJoin());
        b.saveButton.setOnClickListener(v -> {
            if (baseUrl() == null) return;
            Prefs.save(this, text(b.urlInput.getText()), text(b.tokenInput.getText()));
            Toast.makeText(this, "已保存", Toast.LENGTH_SHORT).show();
            finish();
        });

        b.floatingRow.setOnClickListener(v -> toggleFloatingTimer());
        buildTimerRows();
        setupTheme();
        buildDataRows();
        ItemMenuRowBinding update = ItemMenuRowBinding.inflate(getLayoutInflater(), b.aboutContainer, true);
        update.title.setText("检查更新");
        update.subtitle.setText("当前版本 " + BuildConfig.VERSION_NAME);
        update.getRoot().setOnClickListener(v -> Updater.checkManually(this));
    }

    // ---------- 服务器 ----------

    private String baseUrl() {
        String url = ApiClient.baseUrl(text(b.urlInput.getText()));
        if (url == null) Toast.makeText(this, "服务器地址格式不对", Toast.LENGTH_SHORT).show();
        return url;
    }

    private void test() {
        String url = baseUrl();
        if (url == null) return;
        b.testButton.setEnabled(false);
        b.testButton.setText("连接中…");
        ApiClient.build(url, text(b.tokenInput.getText())).today().enqueue(new ApiCallback<Models.Today>(this) {
            @Override
            public void onFinally() {
                b.testButton.setEnabled(true);
                b.testButton.setText("测试连接");
            }

            @Override
            public void onSuccess(Models.Today body) {
                Toast.makeText(SettingsActivity.this, "连接成功", Toast.LENGTH_SHORT).show();
            }
        });
    }

    /** 用邀请码加入：服务器新建账号并返回口令，直接保存，用户不用看到口令 */
    private void showJoin() {
        String url = baseUrl();
        if (url == null) return;
        DialogJoinBinding j = DialogJoinBinding.inflate(getLayoutInflater());
        if (!text(b.tokenInput.getText()).isEmpty()) {
            j.note.setText("已经填了访问口令。用邀请码加入会换成一个新账号，原来账号的数据还在服务器上，但这台手机就看不到了。");
        }
        AlertDialog dialog = new MaterialAlertDialogBuilder(this)
                .setTitle("用邀请码加入")
                .setView(j.getRoot())
                .setNegativeButton("取消", null)
                .setPositiveButton("加入", null)
                .show();
        Button join = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
        // 自己处理点击，填错时对话框不关
        join.setOnClickListener(v -> {
            String code = text(j.codeInput.getText());
            String name = text(j.nameInput.getText());
            if (code.isEmpty() || name.isEmpty()) {
                Toast.makeText(this, "邀请码和名字都要填", Toast.LENGTH_SHORT).show();
                return;
            }
            join.setEnabled(false);
            ApiClient.build(url, "").join(new Models.JoinRequest(code, name)).enqueue(new ApiCallback<Models.JoinResult>(this) {
                @Override
                public void onFinally() {
                    join.setEnabled(true);
                }

                @Override
                public void onSuccess(Models.JoinResult body) {
                    Prefs.save(SettingsActivity.this, text(b.urlInput.getText()), body.token);
                    dialog.dismiss();
                    Toast.makeText(SettingsActivity.this, "加入成功，欢迎 " + name, Toast.LENGTH_SHORT).show();
                    finish();
                }
            });
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 从系统授权页回来时刷新开关；正在休息的话悬浮窗马上出来
        renderFloatingTimer();
        renderLockScreen();
        renderBackground();
        renderExactAlarm();
        TimerService.refreshFloating();
        RestAlarm.refresh(this); // 闹钟权限可能刚改过，正在休息的话按新权限重新定
    }

    // ---------- 训练计时 ----------

    /** 锁屏和后台：都是系统设置，App 只能带用户过去 */
    private void buildTimerRows() {
        addRowDivider(b.timerContainer);
        lockRow = ItemMenuRowBinding.inflate(getLayoutInflater(), b.timerContainer, true);
        lockRow.title.setText("锁屏显示计时");
        lockRow.getRoot().setOnClickListener(v -> BackgroundAccess.openNotificationSettings(this));

        addRowDivider(b.timerContainer);
        backgroundRow = ItemMenuRowBinding.inflate(getLayoutInflater(), b.timerContainer, true);
        backgroundRow.title.setText("后台保持计时");
        backgroundRow.getRoot().setOnClickListener(v -> BackgroundAccess.openBatterySettings(this));

        if (BackgroundAccess.needsExactAlarmAccess()) {
            addRowDivider(b.timerContainer);
            exactAlarmRow = ItemMenuRowBinding.inflate(getLayoutInflater(), b.timerContainer, true);
            exactAlarmRow.title.setText("息屏准时提醒");
            exactAlarmRow.getRoot().setOnClickListener(v -> {
                if (BackgroundAccess.canChangeExactAlarmAccess(this)) BackgroundAccess.openExactAlarmSettings(this);
            });
        }
    }

    private void renderExactAlarm() {
        if (exactAlarmRow == null) return;
        exactAlarmRow.chevron.setVisibility(BackgroundAccess.canChangeExactAlarmAccess(this) ? View.VISIBLE : View.GONE);
        String text = BackgroundAccess.canScheduleExactAlarms(this)
                ? "系统闹钟可用：休息结束会发出提醒，休息期间系统可能显示闹钟图标"
                : "没有允许「闹钟和提醒」，息屏时休息结束的震动可能晚到。点这里去开启";
        // 这里写的是实际发生的情况，不只是权限状态：锁屏没感觉到震动时，看这一行就知道提醒是晚了还是准时到了
        String last = RestAlarm.lastDeliveryText(this);
        exactAlarmRow.subtitle.setText(last == null ? text : text + "\n" + last);
    }

    private void renderLockScreen() {
        if (lockRow == null) return;
        String text;
        if (BackgroundAccess.liveUpdatesAllowed(this)) {
            text = "计时显示成系统的「实时活动」：锁屏顶部和状态栏都有倒计时，由系统走时。看不到的话点这里检查通知设置";
        } else if (BackgroundAccess.supportsLiveUpdates()) {
            text = "Evolve 的「实时活动」被关掉了，锁屏和状态栏不显示倒计时。点这里打开";
        } else {
            text = "锁屏时看的是通知栏里的计时（悬浮窗系统不让显示在锁屏上）。"
                    + (BackgroundAccess.isXiaomi() ? "点这里打开 Evolve 的「锁屏通知」" : "看不到的话点这里，允许在锁屏上显示通知");
        }
        lockRow.subtitle.setText(text);
    }

    private void renderBackground() {
        if (backgroundRow == null) return;
        boolean xiaomi = BackgroundAccess.isXiaomi();
        String text;
        long[] stalls = Prefs.timerStalls(this);
        if (stalls != null && System.currentTimeMillis() - stalls[0] < 7 * 24 * 3600_000L) {
            // 计时服务实际检测到被冻结过：直接说清楚，不只是猜
            Calendar at = Calendar.getInstance();
            at.setTimeInMillis(stalls[0]);
            text = "最近一次训练（" + Format.monthDay(at) + "）Evolve 在后台被系统暂停了 "
                    + stalls[1] + " 次，最长 " + Math.round(stalls[2] / 1000.0) + " 秒，这期间悬浮窗停住不动。"
                    + (BackgroundAccess.isUnrestricted(this)
                    ? (xiaomi ? "点这里把「省电策略」改成「无限制」" : "点这里检查后台运行设置")
                    : "点这里允许后台运行" + (xiaomi ? "，然后在「省电策略」里选「无限制」" : ""));
        } else if (!BackgroundAccess.isUnrestricted(this)) {
            text = "切到其他 App 时悬浮窗卡住不动，是系统把 Evolve 冻结了。点这里允许后台运行"
                    + (xiaomi ? "，然后在「省电策略」里选「无限制」" : "");
        } else {
            text = xiaomi ? "已允许后台运行。悬浮窗还会卡住的话，点这里把「省电策略」改成「无限制」" : "已允许后台运行";
        }
        backgroundRow.subtitle.setText(text);
    }

    private void toggleFloatingTimer() {
        if (Prefs.floatingTimer(this) && FloatingTimer.hasPermission(this)) {
            Prefs.setFloatingTimer(this, false);
        } else {
            Prefs.setFloatingTimer(this, true);
            if (!FloatingTimer.hasPermission(this)) FloatingTimer.openPermissionSettings(this);
        }
        renderFloatingTimer();
        TimerService.refreshFloating();
    }

    private void renderFloatingTimer() {
        boolean wanted = Prefs.floatingTimer(this);
        boolean permitted = FloatingTimer.hasPermission(this);
        b.floatingSwitch.setChecked(wanted && permitted);
        b.floatingSubtitle.setText(wanted && !permitted
                ? "需要允许 Evolve「显示在其他应用上层」，点这里去开启"
                : "休息和计时时，切到其他 App 也在屏幕顶部显示剩余时间；可以拖动，点一下回到 Evolve");
    }

    // ---------- 外观 ----------

    private void setupTheme() {
        int mode = Prefs.nightMode(this);
        b.themeGroup.check(mode == AppCompatDelegate.MODE_NIGHT_NO ? R.id.theme_light
                : mode == AppCompatDelegate.MODE_NIGHT_YES ? R.id.theme_dark
                : R.id.theme_system);
        b.themeGroup.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            int id = ids.get(0);
            Prefs.setNightMode(this, id == R.id.theme_light ? AppCompatDelegate.MODE_NIGHT_NO
                    : id == R.id.theme_dark ? AppCompatDelegate.MODE_NIGHT_YES
                    : AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM);
        });
    }

    // ---------- 数据管理 ----------

    private void buildDataRows() {
        for (int i = 0; i < RESETS.length; i++) {
            String[] r = RESETS[i];
            if (i > 0) addRowDivider(b.dataContainer);
            ItemMenuRowBinding row = ItemMenuRowBinding.inflate(getLayoutInflater(), b.dataContainer, true);
            row.title.setText(r[0]);
            row.subtitle.setText(r[1]);
            if (r[2].equals("all")) row.title.setTextColor(ContextCompat.getColor(this, R.color.accent));
            row.getRoot().setOnClickListener(v -> confirmReset(r[0], r[1], r[2]));
        }
    }

    private void confirmReset(String title, String detail, String scope) {
        if (!ApiClient.isConfigured(this)) {
            Toast.makeText(this, "先填好服务器地址和访问口令", Toast.LENGTH_SHORT).show();
            return;
        }
        boolean all = scope.equals("all");
        MaterialAlertDialogBuilder builder = new MaterialAlertDialogBuilder(this)
                .setTitle(title + "？")
                .setMessage(detail + "。删除后无法恢复。" + (all ? "\n\n请输入「删除」确认。" : ""))
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (d, which) -> reset(title, scope));

        TextInputEditText confirm = null;
        if (all) {
            TextInputLayout layout = new TextInputLayout(this);
            confirm = new TextInputEditText(layout.getContext());
            layout.addView(confirm);
            int pad = (int) (24 * getResources().getDisplayMetrics().density);
            FrameLayout wrap = new FrameLayout(this);
            wrap.setPadding(pad, 0, pad, 0);
            wrap.addView(layout);
            builder.setView(wrap);
        }
        AlertDialog dialog = builder.show();
        Button positive = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
        int accent = ContextCompat.getColor(this, R.color.accent);
        positive.setTextColor(new ColorStateList(
                new int[][]{{-android.R.attr.state_enabled}, {}},
                new int[]{(accent & 0x00FFFFFF) | 0x59000000, accent}));
        if (confirm != null) {
            positive.setEnabled(false);
            confirm.addTextChangedListener(new TextWatcher() {
                @Override
                public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

                @Override
                public void onTextChanged(CharSequence s, int start, int before, int count) {}

                @Override
                public void afterTextChanged(Editable s) {
                    positive.setEnabled("删除".contentEquals(s.toString().trim()));
                }
            });
        }
    }

    private void reset(String title, String scope) {
        ApiClient.get(this).resetData(scope).enqueue(new ApiCallback<Models.Ok>(this) {
            @Override
            public void onSuccess(Models.Ok body) {
                Toast.makeText(SettingsActivity.this, scope.equals("all") ? "已全部重置" : "已" + title,
                        Toast.LENGTH_SHORT).show();
            }
        });
    }

    // ---------- 通用 ----------

    private void addRowDivider(ViewGroup parent) {
        View line = new View(this);
        int inset = (int) (18 * getResources().getDisplayMetrics().density);
        ViewGroup.MarginLayoutParams lp = new ViewGroup.MarginLayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1);
        lp.setMarginStart(inset);
        lp.setMarginEnd(inset);
        line.setLayoutParams(lp);
        line.setBackgroundColor(ContextCompat.getColor(this, R.color.line));
        parent.addView(line);
    }

    private static String text(CharSequence s) {
        return s == null ? "" : s.toString().trim();
    }
}
