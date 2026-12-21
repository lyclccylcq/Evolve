package com.example.evolve.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;

import androidx.appcompat.app.AlertDialog;

import com.example.evolve.databinding.DialogDisplayNameBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.function.Consumer;

/** 用户名是榜单和主页的显示名。只有保存成功后才关闭编辑框。 */
final class DisplayName {
    private final DialogDisplayNameBinding b;
    private final AlertDialog dialog;

    DisplayName(Context context, String current, Consumer<String> save) {
        b = DialogDisplayNameBinding.inflate(LayoutInflater.from(context));
        b.nameInput.setText(current);
        b.nameInput.setSelection(current.length());
        dialog = new MaterialAlertDialogBuilder(context)
                .setTitle("修改用户名")
                .setView(b.getRoot())
                .setNegativeButton("取消", null)
                .setPositiveButton("保存", null)
                .create();
        dialog.setOnShowListener(ignored -> {
            Button button = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
            button.setOnClickListener(v -> {
                if (!button.isEnabled()) return;
                String name = trim(String.valueOf(b.nameInput.getText()));
                String error = error(name);
                if (error != null) {
                    b.nameLayout.setError(error);
                } else if (name.equals(current)) {
                    dismiss();
                } else {
                    b.nameLayout.setError(null);
                    busy(true);
                    save.accept(name);
                }
            });
            b.nameInput.setOnEditorActionListener((v, action, event) -> {
                if (action != EditorInfo.IME_ACTION_DONE) return false;
                button.performClick();
                return true;
            });
            b.nameInput.requestFocus();
        });
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        dialog.show();
    }

    void dismiss() { dialog.dismiss(); }

    void failed(String message) {
        busy(false);
        b.nameLayout.setError(message);
        b.nameInput.requestFocus();
    }

    private void busy(boolean saving) {
        dialog.setCancelable(!saving);
        dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(!saving);
        Button button = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
        button.setEnabled(!saving);
        button.setText(saving ? "保存中…" : "保存");
        b.nameLayout.setEnabled(!saving);
    }

    static String trim(String raw) {
        int first = 0, last = raw.length();
        while (first < last && space(raw.charAt(first))) first++;
        while (last > first && space(raw.charAt(last - 1))) last--;
        return raw.substring(first, last);
    }

    private static boolean space(char c) {
        return Character.isWhitespace(c) || Character.isSpaceChar(c);
    }

    // 按 Unicode 码点计数，避免把一个补充平面字符算作两字。
    static String error(String name) {
        if (name.isEmpty()) return "请输入用户名";
        if (name.codePointCount(0, name.length()) > 20) return "用户名最多 20 个字符";
        boolean visible = false;
        for (int i = 0; i < name.length();) {
            int c = name.codePointAt(i);
            i += Character.charCount(c);
            int type = Character.getType(c);
            if (type == Character.CONTROL || type == Character.SURROGATE
                    || type == Character.LINE_SEPARATOR || type == Character.PARAGRAPH_SEPARATOR
                    || (type == Character.FORMAT && c != 0x200d)) return "用户名不能包含换行或控制字符";
            if (type != Character.FORMAT && type != Character.SPACE_SEPARATOR
                    && type != Character.NON_SPACING_MARK && type != Character.COMBINING_SPACING_MARK
                    && type != Character.ENCLOSING_MARK && type != Character.PRIVATE_USE) visible = true;
        }
        return visible ? null : "请填写可见的用户名";
    }
}
