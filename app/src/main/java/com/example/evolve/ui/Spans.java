package com.example.evolve.ui;

import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.RelativeSizeSpan;

final class Spans {
    private Spans() {}

    /** 数字正常大小，单位缩小：「16.2 t」「4 次」 */
    static CharSequence withUnit(String value, String unit) {
        SpannableStringBuilder sb = new SpannableStringBuilder(value);
        if (unit == null || unit.isEmpty()) return sb;
        sb.append(' ');
        int start = sb.length();
        sb.append(unit);
        sb.setSpan(new RelativeSizeSpan(0.6f), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return sb;
    }

    /** "16.2 t" → 数字 + 缩小的单位 */
    static CharSequence splitUnit(String text) {
        int space = text.lastIndexOf(' ');
        return space < 0 ? text : withUnit(text.substring(0, space), text.substring(space + 1));
    }
}
