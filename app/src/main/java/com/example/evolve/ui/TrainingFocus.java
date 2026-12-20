package com.example.evolve.ui;

/** 仅识别明确的部位词，不分析动作、备注或用户资料。 */
enum TrainingFocus {
    CHEST("胸部"), BACK("背部"), SHOULDERS("肩部"), ARMS("手臂"), CORE("核心"),
    LEGS("腿部"), GLUTES("臀部"), UPPER("上肢"), LOWER("下肢"), NONE("");

    final String title;

    TrainingFocus(String title) {
        this.title = title;
    }

    static TrainingFocus of(String title) {
        switch (title) {
            case "胸": case "胸部": case "胸肌": return CHEST;
            case "背": case "背部": case "背肌": return BACK;
            case "肩": case "肩部": case "三角肌": return SHOULDERS;
            case "手臂": case "臂部": case "臂": return ARMS;
            case "腹": case "腹部": case "腹肌": case "核心": return CORE;
            case "腿": case "腿部": return LEGS;
            case "臀": case "臀部": case "臀肌": return GLUTES;
            case "上肢": return UPPER;
            case "下肢": return LOWER;
            default: return NONE;
        }
    }

    // 仅细化上肢、下肢这样的概括名称。混合标题、强度和自由文本不猜测。
    static String refine(String main, String original) {
        TrainingFocus group = of(main);
        if (group != UPPER && group != LOWER) return main;
        String[] parts = original.split("[（(]", 2);
        if (parts.length != 2) return main;
        String[] detail = parts[1].split("[）)]", 2);
        if (detail.length != 2) return main;
        TrainingFocus first = of(detail[0].split("[+＋、/／,，]", 2)[0].trim());
        if (group == UPPER && (first == CHEST || first == BACK || first == SHOULDERS || first == ARMS)) {
            return first.title;
        }
        if (group == LOWER) {
            if (first == LEGS || first == GLUTES) return first.title;
            if (detail[0].trim().matches("股四头肌?(?:为主)?")) return LEGS.title;
        }
        return main;
    }
}
