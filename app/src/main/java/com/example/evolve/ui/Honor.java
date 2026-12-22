package com.example.evolve.ui;

/** 徽章仅负责样式。资格、称号名称及实际佩戴项均由服务端确定。 */
final class Honor {
    enum Grade {
        BASIC("新秀"), MINT("进阶"), BLUE("精英"), VIOLET("史诗"), GOLD("传奇"), ROSE("神话"), JADE("趣味");

        final String label;
        Grade(String label) { this.label = label; }
    }

    // 12 × 12 原生像素图，# 主色、+ 高光、. 透明。
    enum Mark {
        SEED(
                "............",
                "........####",
                ".......#+++#",
                ".###..#++##.",
                ".#++#.#.##..",
                "..####.#....",
                ".....##.....",
                ".....##.....",
                "..########..",
                "..#++++++#..",
                "...######...",
                "............"),
        FIRE(
                "......##....",
                ".....#+#....",
                "....#++##...",
                "..#.#+++#...",
                "..##++++##..",
                ".#+++++++##.",
                ".#++++.+++#.",
                ".#++#..#++#.",
                ".#++#..#+##.",
                "..##....##..",
                "...######...",
                "............"),
        BAR(
                ".........+..",
                "..##....##..",
                "..##....##..",
                "#+##....##+#",
                "#+##++++##+#",
                "############",
                "#+##....##+#",
                "..##....##..",
                "..##....##..",
                "............",
                "...+.+.+....",
                "............"),
        HEART(
                "............",
                ".####..####.",
                "#++++##++++#",
                "#++#+++++++#",
                "#++#+++++++#",
                "#++++##++++#",
                ".#+##++##+#.",
                "..#++++++#..",
                "...#++++#...",
                "....#++#....",
                ".....##.....",
                "............"),
        WINGS(
                "#..........#",
                "##........##",
                "#++#....#++#",
                ".#++####++#.",
                "..##++++##..",
                ".#++#++#++#.",
                "..###++###..",
                "...##++##...",
                "....#++#....",
                ".....##.....",
                ".....##.....",
                "............"),
        FLEX(
                "............",
                "..####......",
                "..#++##.....",
                "..####......",
                ".#++#...###.",
                ".#++#.##+++#",
                ".#++##+++++#",
                "#++++++++++#",
                "#+++++####+.",
                ".######.....",
                "............",
                "............"),
        SHIELD(
                ".....##.....",
                "..###++###..",
                ".#++++++++#.",
                ".#++#++#++#.",
                ".#++####++#.",
                ".#++#++#++#.",
                ".#++####++#.",
                "..#+#++#+#..",
                "..#++++++#..",
                "...##++##...",
                ".....##.....",
                "............"),
        SHOE(
                "............",
                "..##........",
                "..#+###..##.",
                "..#+++###+#.",
                "..##++++++#.",
                "..#++#++++#.",
                ".#++#+++++#.",
                "#++++++##+#.",
                "#++####+++#.",
                "###########.",
                "............",
                "............"),
        CROWN(
                ".....##.....",
                ".....++.....",
                ".#........#.",
                "##...##...##",
                "#+#.#++#.#+#",
                "#+##++++##+#",
                ".#+##++##+#.",
                ".##########.",
                "............",
                "..++++++++..",
                "..########..",
                "............");

        final String[] pixels;
        Mark(String... pixels) { this.pixels = pixels; }
    }

    final Grade grade;
    final Mark mark;

    private Honor(Grade grade, Mark mark) {
        this.grade = grade;
        this.mark = mark;
    }

    static Honor of(String id) {
        if (id == null) return basic();
        switch (id) {
            case "first": return new Honor(Grade.BASIC, Mark.FIRE);
            case "spark": return new Honor(Grade.MINT, Mark.FIRE);
            case "regular": return new Honor(Grade.BLUE, Mark.FIRE);
            case "orbit": return new Honor(Grade.VIOLET, Mark.FIRE);
            case "century": return new Honor(Grade.GOLD, Mark.FIRE);
            case "weight_1t": return new Honor(Grade.BASIC, Mark.BAR);
            case "weight_5t": return new Honor(Grade.MINT, Mark.BAR);
            case "weight_10t": return new Honor(Grade.BLUE, Mark.BAR);
            case "weight_50t": return new Honor(Grade.VIOLET, Mark.BAR);
            case "weight_100t": return new Honor(Grade.GOLD, Mark.BAR);
            case "weight_500t": case "weight_1000t": return new Honor(Grade.ROSE, Mark.BAR);
            default:
                if (id.startsWith("bmi_")) return new Honor(Grade.JADE, Mark.HEART);
                int divider = id.indexOf('_');
                if (divider < 1) return basic();
                Mark mark;
                switch (id.substring(0, divider)) {
                    case "back": mark = Mark.WINGS; break;
                    case "upper": mark = Mark.FLEX; break;
                    case "lower": mark = Mark.SHOE; break;
                    case "core": mark = Mark.SHIELD; break;
                    default: return basic();
                }
                switch (id.substring(divider + 1)) {
                    case "20": return new Honor(Grade.MINT, mark);
                    case "80": return new Honor(Grade.BLUE, mark);
                    case "200": return new Honor(Grade.VIOLET, mark);
                    case "500": return new Honor(Grade.GOLD, mark);
                    default: return new Honor(Grade.BASIC, mark);
                }
        }
    }

    private static Honor basic() { return new Honor(Grade.BASIC, Mark.SEED); }
}
