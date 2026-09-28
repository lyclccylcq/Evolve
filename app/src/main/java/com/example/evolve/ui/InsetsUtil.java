package com.example.evolve.ui;

import android.view.View;

import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

/** targetSdk 35+ 强制全面屏绘制，这里手动给根布局留出状态栏/导航栏/键盘的空间。 */
final class InsetsUtil {
    private InsetsUtil() {}

    /**
     * @param bottomBar 自己会处理导航栏高度的底部栏（BottomNavigationView），键盘弹出时隐藏；没有则传 null
     */
    static void apply(View root, View bottomBar) {
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, windowInsets) -> {
            Insets bars = windowInsets.getInsets(WindowInsetsCompat.Type.systemBars());
            Insets ime = windowInsets.getInsets(WindowInsetsCompat.Type.ime());
            boolean imeVisible = windowInsets.isVisible(WindowInsetsCompat.Type.ime());
            int bottom;
            if (bottomBar != null) {
                bottomBar.setVisibility(imeVisible ? View.GONE : View.VISIBLE);
                bottom = imeVisible ? ime.bottom : 0;
            } else {
                bottom = Math.max(bars.bottom, ime.bottom);
            }
            v.setPadding(bars.left, bars.top, bars.right, bottom);
            return windowInsets;
        });
    }
}
