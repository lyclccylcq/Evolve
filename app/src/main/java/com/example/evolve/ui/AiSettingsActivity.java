package com.example.evolve.ui;

import android.graphics.Rect;
import android.os.Bundle;
import android.view.WindowManager;
import android.widget.Toast;
import androidx.appcompat.app.AppCompatActivity;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ActivityAiSettingsBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import java.util.function.Consumer;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** Per-account AI configuration. API keys exist only in the current input/request, never saved state. */
public final class AiSettingsActivity extends AppCompatActivity {
    private ActivityAiSettingsBinding b;
    private String account;
    private Call<?> pending;
    private boolean loaded;
    private boolean restoredDraft;
    private boolean busy;
    private boolean available;
    private boolean configured;
    private String savedUrl;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!ApiClient.isConfigured(this)) { finish(); return; }
        account = ApiClient.accountKey(this);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        b = ActivityAiSettingsBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());
        b.testButton.setOnClickListener(v -> submit(false));
        b.saveButton.setOnClickListener(v -> submit(true));
        b.deleteButton.setOnClickListener(v -> new MaterialAlertDialogBuilder(this)
                .setTitle("删除个人 AI 配置？")
                .setMessage("后续 AI 调用将停止，训练与饮食记录保留。已经发出的请求可能仍会完成。")
                .setNegativeButton("取消", null).setPositiveButton("删除配置", (d, which) -> deleteConfig()).show());
        if (state != null && state.getBoolean("public_draft")) {
            restoredDraft = true;
            b.urlInput.setText(state.getString("api_url", ""));
            b.modelInput.setText(state.getString("model", ""));
            b.protocolGroup.check(state.getBoolean("chat") ? b.chatProtocol.getId() : b.responsesProtocol.getId());
            b.visionSwitch.setChecked(state.getBoolean("vision"));
        }
        setBusy(false);
    }

    private boolean alive() {
        return b != null && !isFinishing() && !isDestroyed() && account.equals(ApiClient.accountKey(this));
    }

    @Override protected void onResume() {
        super.onResume();
        if (!alive()) { finish(); return; }
        if (!loaded) load();
    }

    @Override protected void onPause() {
        if (pending != null) {
            pending.cancel(); pending = null; loaded = false;
            b.keyInput.setText("");
            setBusy(false);
        }
        super.onPause();
    }

    @Override protected void onDestroy() {
        if (pending != null) pending.cancel();
        b = null;
        super.onDestroy();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        // Only public fields survive rotation/process recreation. Never put an API key or account token here.
        if (b != null && loaded) {
            state.putBoolean("public_draft", true);
            state.putString("api_url", text(b.urlInput.getText()));
            state.putString("model", text(b.modelInput.getText()));
            state.putBoolean("chat", b.chatProtocol.isChecked());
            state.putBoolean("vision", b.visionSwitch.isChecked());
        }
        super.onSaveInstanceState(state);
    }

    private Api api() { return ApiClient.get(this); }
    private static String text(CharSequence value) { return value == null ? "" : value.toString().trim(); }

    private void setBusy(boolean value) {
        busy = value;
        boolean editable = loaded && !busy;
        b.urlInput.setEnabled(editable); b.modelInput.setEnabled(editable); b.keyInput.setEnabled(editable);
        b.responsesProtocol.setEnabled(editable); b.chatProtocol.setEnabled(editable); b.visionSwitch.setEnabled(editable);
        b.testButton.setEnabled(editable && available); b.saveButton.setEnabled(editable && available);
        b.deleteButton.setEnabled(editable && configured);
    }

    private void load() {
        setBusy(true);
        request(api().aiConfig(), status -> {
            loaded = true;
            render(status, !restoredDraft);
            restoredDraft = false;
        });
    }

    private void showError(String message) {
        b.statusText.setText(message);
        b.statusText.post(() -> {
            if (alive()) b.statusText.requestRectangleOnScreen(
                    new Rect(0, 0, b.statusText.getWidth(), b.statusText.getHeight()));
        });
    }

    private <T> void request(Call<T> call, Consumer<T> success) {
        pending = call;
        call.enqueue(new Callback<T>() {
            private boolean finishRequest() {
                if (!alive() || call.isCanceled() || call != pending) return false;
                pending = null;
                setBusy(false);
                return true;
            }

            @Override public void onResponse(Call<T> request, Response<T> response) {
                if (!finishRequest()) return;
                if (response.isSuccessful() && response.body() != null) success.accept(response.body());
                else showError(CoachIssue.http(response).settingsText());
            }

            @Override public void onFailure(Call<T> request, Throwable error) {
                if (finishRequest()) showError(CoachIssue.connection(error).settingsText());
            }
        });
    }

    private void render(Models.AiConfigStatus status, boolean fill) {
        configured = status.configured; available = status.available; savedUrl = status.baseUrl;
        if (available) b.statusText.setText(status.message == null ? "" : status.message);
        else showError(CoachIssue.unavailable(status.diagnosis).settingsText());
        b.keyLayout.setHelperText(status.apiKeySaved ? "Key 已加密保存；留空保留，更换地址时需重新填写" : "填写你自己的 API Key，费用由对应服务商计费");
        if (fill) {
            b.urlInput.setText(status.baseUrl == null ? "" : status.baseUrl);
            b.modelInput.setText(status.model == null ? "" : status.model);
            b.keyInput.setText("");
            b.protocolGroup.check("chat_completions".equals(status.protocol) ? b.chatProtocol.getId() : b.responsesProtocol.getId());
            b.visionSwitch.setChecked(status.vision);
        }
        setBusy(false);
    }

    private Models.AiConfigRequest form() {
        String url = text(b.urlInput.getText()), model = text(b.modelInput.getText()), key = text(b.keyInput.getText());
        String error = AiSettingsForm.error(url, model, key, configured, savedUrl);
        if (error != null) { showError("AI 设置 · " + error); return null; }
        return AiSettingsForm.request(url, model, key, b.chatProtocol.isChecked(), b.visionSwitch.isChecked());
    }

    private void submit(boolean save) {
        if (busy || !available) return;
        Models.AiConfigRequest body = form(); if (body == null) return;
        setBusy(true); b.statusText.setText(save ? "正在测试并保存…" : "正在测试连接与工具能力…");
        if (save) {
            request(api().saveAiConfig(body), status -> {
                render(status, true);
                if (status.available && status.configured)
                    Toast.makeText(this, "个人 AI 配置已保存", Toast.LENGTH_SHORT).show();
            });
        } else {
            request(api().testAiConfig(body), result -> {
                if (result.ok) b.statusText.setText(result.message);
                else showError("AI 服务 · 连接测试未通过，请核对配置后重试。");
            });
        }
    }

    private void deleteConfig() {
        if (busy) return;
        setBusy(true);
        request(api().deleteAiConfig(), status -> render(status, true));
    }
}
