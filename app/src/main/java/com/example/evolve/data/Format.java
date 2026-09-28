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

    /** "2026-09-28" → "9月28日 周一" */
    public static String friendlyDate(String iso) {
        try {
            Date date = new SimpleDateFormat("yyyy-MM-dd", Locale.US).parse(iso);
            Calendar cal = Calendar.getInstance();
            cal.setTime(date);
            return (cal.get(Calendar.MONTH) + 1) + "月" + cal.get(Calendar.DAY_OF_MONTH) + "日 "
                    + WEEKDAYS[cal.get(Calendar.DAY_OF_WEEK) - 1];
        } catch (Exception e) {
            return iso;
        }
    }

    public static String weight(double kg) {
        return kg > 0 ? num(kg) + " kg" : "自重";
    }

    public static boolean isBlank(String s) {
        return s == null || s.trim().isEmpty();
    }
}
