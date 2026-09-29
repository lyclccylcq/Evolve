package com.example.evolve.ui;

import android.os.Bundle;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.ActivitySettingsBinding;

public class SettingsActivity extends AppCompatActivity {
    private ActivitySettingsBinding b;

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
        b.saveButton.setOnClickListener(v -> {
            if (baseUrl() == null) return;
            Prefs.save(this, text(b.urlInput.getText()), text(b.tokenInput.getText()));
            Toast.makeText(this, "已保存", Toast.LENGTH_SHORT).show();
            finish();
        });
    }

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

    private static String text(CharSequence s) {
        return s == null ? "" : s.toString().trim();
    }
}
