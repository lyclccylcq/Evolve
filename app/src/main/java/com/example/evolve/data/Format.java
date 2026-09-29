package com.example.evolve.data;

import java.text.DecimalFormat;
import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;
import java.util.Locale;

public final class Format {
    private static final String[] WEEKDAYS = {"周日", "周一", "周二", "周三", "周四", "周五", "周六"};

    private Format() {}

    /** 62.5 → "62.5"，60.0 → "60" */
    public static String num(double value) {
        return new DecimalFormat("0.##").format(value);
    }

    public static String isoDate(Calendar cal) {
        return new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(cal.getTime());
    }

    public static Calendar parseDate(String iso) {
        Calendar cal = Calendar.getInstance();
        try {
            Date date = new SimpleDateFormat("yyyy-MM-dd", Locale.US).parse(iso);
            if (date != null) cal.setTime(date);
        } catch (Exception ignored) {
            // 保持今天
        }
        return cal;
    }

    public static String weekday(Calendar cal) {
        return WEEKDAYS[cal.get(Calendar.DAY_OF_WEEK) - 1];
    }

    /** "9月28日" */
    public static String monthDay(Calendar cal) {
        return (cal.get(Calendar.MONTH) + 1) + "月" + cal.get(Calendar.DAY_OF_MONTH) + "日";
    }

    /** "2026-09-28" → "9月28日 周一" */
    public static String friendlyDate(String iso) {
        Calendar cal = parseDate(iso);
        return monthDay(cal) + " " + weekday(cal);
    }

    public static String weight(double kg) {
        return kg > 0 ? num(kg) + " kg" : "自重";
    }

    /** 训练容量：不到 1 吨显示 kg，否则显示吨 */
    public static String volume(double kg) {
        return kg >= 1000 ? num(Math.round(kg / 100) / 10.0) + " t" : num(Math.round(kg)) + " kg";
    }

    public static String rest(int seconds) {
        if (seconds >= 60 && seconds % 60 == 0) return seconds / 60 + " 分钟";
        return seconds + " 秒";
    }

    public static boolean isBlank(String s) {
        return s == null || s.trim().isEmpty();
    }
}
