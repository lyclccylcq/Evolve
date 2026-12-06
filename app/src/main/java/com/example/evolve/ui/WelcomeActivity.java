package com.example.evolve.ui;

import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.widget.EditText;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.appcompat.app.AppCompatActivity;
import androidx.lifecycle.ViewModelProvider;

import com.example.evolve.databinding.ActivityWelcomeBinding;

/** 首次加入和回到原账号是两条明确的路径。 */
public class WelcomeActivity extends AppCompatActivity {
    static final String EXTRA_LOGIN = "existing_account";
    static final String EXTRA_SERVER = "account_server";
    private ActivityWelcomeBinding b;
    private WelcomeViewModel model;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        b = ActivityWelcomeBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        model = new ViewModelProvider(this).get(WelcomeViewModel.class);
        if (state == null && getIntent().getBooleanExtra(EXTRA_LOGIN, false)) model.login = true;
        if (state == null && getIntent().hasExtra(EXTRA_SERVER)) {
            model.server = getIntent().getStringExtra(EXTRA_SERVER);
        }
        watch(b.serverInput, value -> model.server = value);
        watch(b.nameInput, value -> model.name = value);
        watch(b.codeInput, value -> model.code = value);
        watch(b.tokenInput, value -> model.token = value);
        b.joinMode.setOnClickListener(v -> model.mode(false));
        b.loginMode.setOnClickListener(v -> model.mode(true));
        b.advancedButton.setOnClickListener(v -> { model.advanced = !model.advanced; render(); });
        b.submitButton.setOnClickListener(v -> model.submit());
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() {
                if (model.busy) Toast.makeText(WelcomeActivity.this, "正在处理账号，请稍候", Toast.LENGTH_SHORT).show();
                else finish();
            }
        });
        model.updates.observe(this, ignored -> {
            if (model.completed) AccountSession.openHome(this, MainActivity.TAB_TODAY, false);
            else render();
        });
        Updater.checkOnLaunch(this);
    }

    @Override protected void onResume() {
        super.onResume();
        Updater.resumePendingInstall(this);
    }

    private void render() {
        b.modeGroup.check(model.login ? b.loginMode.getId() : b.joinMode.getId());
        b.joinFields.setVisibility(model.login ? View.GONE : View.VISIBLE);
        b.tokenLayout.setVisibility(model.login ? View.VISIBLE : View.GONE);
        b.accountHelp.setText(model.login
                ? "用原访问口令回到原账号，训练和聊天记录会恢复。口令丢失请联系管理员重置；邀请码会创建新账号。"
                : "向邀请你的朋友获取邀请码。每次加入都会创建独立账号，你的训练和聊天记录单独保存。");
        b.submitButton.setText(model.busy ? (model.login ? "正在验证…" : "正在加入…")
                : (model.login ? "登录原账号" : "加入并开始使用"));
        b.error.setText(model.error);
        b.error.setVisibility(model.error == null ? View.GONE : View.VISIBLE);
        b.serverLayout.setVisibility(model.advanced ? View.VISIBLE : View.GONE);
        b.advancedButton.setText(model.advanced ? "收起服务器设置" : "更换 Evolve 服务器");
        b.serverHelp.setVisibility(model.advanced ? View.VISIBLE : View.GONE);
        for (View view : new View[]{b.joinMode, b.loginMode, b.nameInput, b.codeInput, b.tokenInput,
                b.serverInput, b.submitButton, b.advancedButton}) view.setEnabled(!model.busy);
        fill(b.serverInput, model.server);
        fill(b.nameInput, model.name);
        fill(b.codeInput, model.code);
        fill(b.tokenInput, model.token);
    }

    private interface Change { void set(String value); }
    private static void watch(EditText field, Change change) {
        field.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) { change.set(s.toString()); }
            @Override public void afterTextChanged(Editable s) {}
        });
    }
    private static void fill(EditText field, String value) {
        if (!field.getText().toString().equals(value)) field.setText(value);
    }
}
