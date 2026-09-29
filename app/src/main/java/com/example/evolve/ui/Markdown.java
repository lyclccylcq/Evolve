package com.example.evolve.ui;

import android.graphics.Typeface;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.LeadingMarginSpan;
import android.text.style.StyleSpan;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 把 AI 回复里常见的 Markdown（标题、列表、加粗）转成带样式的文字，避免直接显示 ** 和 #。 */
final class Markdown {
    private static final Pattern HEADING = Pattern.compile("^\\s*#{1,6}\\s+(.*)$");
    private static final Pattern BULLET = Pattern.compile("^(\\s*)[-*+]\\s+(.*)$");
    private static final Pattern RULE = Pattern.compile("^\\s*(-{3,}|\\*{3,}|_{3,})\\s*$");

    private Markdown() {}

    static final String BULLET_PREFIX = "•  ";

    /** @param bulletIndent 列表项折行时的缩进（像素），通常是 "•  " 的宽度 */
    static CharSequence render(String text, int bulletIndent) {
        SpannableStringBuilder out = new SpannableStringBuilder();
        if (text == null) return out;
        String[] lines = text.replace("\r", "").trim().split("\n", -1);
        for (int i = 0; i < lines.length; i++) {
            String line = lines[i];
            if (RULE.matcher(line).matches()) continue;
            boolean heading = false;
            boolean bullet = false;
            Matcher h = HEADING.matcher(line);
            if (h.matches()) {
                line = h.group(1);
                heading = true;
            }
            Matcher b = BULLET.matcher(line);
            if (b.matches()) {
                line = BULLET_PREFIX + b.group(2);
                bullet = true;
            }

            if (out.length() > 0) out.append('\n');
            int start = out.length();
            appendInline(out, line.replace("`", ""));
            if (heading) {
                out.setSpan(new StyleSpan(Typeface.BOLD), start, out.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            }
            if (bullet) {
                out.setSpan(new LeadingMarginSpan.Standard(0, bulletIndent), start, out.length(),
                        Spanned.SPAN_INCLUSIVE_EXCLUSIVE);
            }
        }
        return out;
    }

    /** 处理 **加粗**；没有配对的 ** 原样去掉。 */
    private static void appendInline(SpannableStringBuilder out, String line) {
        int pos = 0;
        while (pos < line.length()) {
            int open = line.indexOf("**", pos);
            int close = open < 0 ? -1 : line.indexOf("**", open + 2);
            if (open < 0 || close < 0) {
                out.append(line.substring(pos).replace("**", ""));
                return;
            }
            out.append(line, pos, open);
            int start = out.length();
            out.append(line, open + 2, close);
            out.setSpan(new StyleSpan(Typeface.BOLD), start, out.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            pos = close + 2;
        }
    }
}
