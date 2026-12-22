package com.example.evolve.ui;

import android.graphics.Rect;
import android.os.Bundle;
import android.view.WindowManager;
import android.app.Dialog;
import androidx.fragment.app.DialogFragment;
import com.example.evolve.R;
import com.example.evolve.data.AccountScope;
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
        b.deepSeekExample.setOnClickListener(v -> showDeepSeekExample());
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
        b.deepSeekExample.setEnabled(editable && available);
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
        request(call, success, issue -> showError(issue.settingsText()));
    }

    private <T> void request(Call<T> call, Consumer<T> success, Consumer<CoachIssue> failure) {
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
                else failure.accept(CoachIssue.http(response));
            }

            @Override public void onFailure(Call<T> request, Throwable error) {
                if (finishRequest()) failure.accept(CoachIssue.connection(error));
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

    private void showDeepSeekExample() {
        Models.AiConfigRequest example = AiSettingsForm.deepSeekExample();
        new MaterialAlertDialogBuilder(this)
                .setTitle("DeepSeek 官方接口")
                .setMessage(example.baseUrl + "\nChat Completions · " + example.model
                        + "\n\n首次建议先测试文字和工具。如需拍照，可开启图片能力后重新测试。"
                        + "教练调用工具时会关闭思考模式。\n\n填入后会清空输入框中的 Key。"
                        + "更换服务请填写对应的 Key，点击「测试并保存」后才会切换。")
                .setNegativeButton("取消", null)
                .setPositiveButton("填入示例", (dialog, which) -> {
                    if (!alive() || busy || !loaded || !available) return;
                    b.keyInput.setText("");
                    b.urlInput.setText(example.baseUrl);
                    b.modelInput.setText(example.model);
                    b.protocolGroup.check(b.chatProtocol.getId());
                    b.visionSwitch.setChecked(example.vision);
                    b.statusText.setText("已填入 DeepSeek 示例，尚未测试或保存");
                }).show();
    }

    private Models.AiConfigRequest form() {
        String url = text(b.urlInput.getText()), model = text(b.modelInput.getText()), key = text(b.keyInput.getText());
        String error = AiSettingsForm.error(url, model, key, configured, savedUrl);
        if (error != null) { showResult(AiTestResult.invalid(error)); return null; }
        return AiSettingsForm.request(url, model, key, b.chatProtocol.isChecked(), b.visionSwitch.isChecked());
    }

    private void submit(boolean save) {
        if (busy || !available) return;
        Models.AiConfigRequest body = form(); if (body == null) return;
        setBusy(true); b.statusText.setText(save ? "正在测试并保存…" : "正在测试连接与工具能力…");
        if (save) {
            request(api().saveAiConfig(body), status -> {
                if (status.available && status.configured && status.apiKeySaved) {
                    render(status, true);
                    showResult(AiTestResult.success(true, status.vision));
                } else {
                    showResult(AiTestResult.failure(true, status.diagnosis == null
                            ? CoachIssue.connection(null) : CoachIssue.unavailable(status.diagnosis)));
                }
            }, issue -> showResult(AiTestResult.failure(true, issue)));
        } else {
            request(api().testAiConfig(body), result -> {
                showResult(result.ok ? AiTestResult.success(false, result.vision)
                        : AiTestResult.failure(false, CoachIssue.unavailable("ai_tools_required")));
            }, issue -> showResult(AiTestResult.failure(false, issue)));
        }
    }

    private void showResult(AiTestResult result) {
        if (!alive()) return;
        b.statusText.setText(result.title + "\n" + result.message);
        if (getSupportFragmentManager().isStateSaved()) return;
        Bundle args = new Bundle();
        args.putString("scope", AccountScope.forIntent(this));
        args.putString("title", result.title);
        args.putString("message", result.message);
        args.putBoolean("passed", result.passed);
        TestDialog dialog = new TestDialog();
        dialog.setArguments(args);
        dialog.showNow(getSupportFragmentManager(), "test_result");
    }

    /** 转屏只恢复结果，不重发请求。 */
    public static final class TestDialog extends DialogFragment {
        @Override public Dialog onCreateDialog(Bundle state) {
            Bundle args = requireArguments();
            return new MaterialAlertDialogBuilder(requireContext())
                    .setIcon(args.getBoolean("passed") ? R.drawable.ic_check_circle : R.drawable.ic_info)
                    .setTitle(args.getString("title"))
                    .setMessage(args.getString("message"))
                    .setPositiveButton("知道了", null).create();
        }

        @Override public void onStart() {
            super.onStart();
            if (!AccountScope.forIntent(requireContext()).equals(requireArguments().getString("scope"))) {
                dismissAllowingStateLoss();
            }
        }
    }

    private void deleteConfig() {
        if (busy) return;
        setBusy(true);
        request(api().deleteAiConfig(), status -> render(status, true));
    }
}
