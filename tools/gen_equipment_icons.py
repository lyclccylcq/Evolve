"""生成器材图标：统一的线条风格，48x48 画布。

输出 app/src/main/res/drawable/eq_<id>.xml（Android 矢量图），
并可选输出一个 HTML 预览页：python3 tools/gen_equipment_icons.py preview.html
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app/src/main/res/drawable"
STROKE = 2.4


def f(v: float) -> str:
    return f"{v:g}"


# ---------- 基本图形：返回 (路径, 是否填充) ----------

def L(x1, y1, x2, y2):
    return f"M{f(x1)},{f(y1)} L{f(x2)},{f(y2)}", False


def P(points, close=False):
    d = "M" + " L".join(f"{f(x)},{f(y)}" for x, y in points)
    return d + (" Z" if close else ""), False


def R(x, y, w, h, r=0, fill=False):
    if r == 0:
        return f"M{f(x)},{f(y)} H{f(x + w)} V{f(y + h)} H{f(x)} Z", fill
    r = min(r, w / 2, h / 2)
    return (
        f"M{f(x + r)},{f(y)} H{f(x + w - r)} A{f(r)},{f(r)} 0 0 1 {f(x + w)},{f(y + r)} "
        f"V{f(y + h - r)} A{f(r)},{f(r)} 0 0 1 {f(x + w - r)},{f(y + h)} "
        f"H{f(x + r)} A{f(r)},{f(r)} 0 0 1 {f(x)},{f(y + h - r)} "
        f"V{f(y + r)} A{f(r)},{f(r)} 0 0 1 {f(x + r)},{f(y)} Z"
    ), fill


def E(cx, cy, rx, ry, fill=False):
    return (
        f"M{f(cx - rx)},{f(cy)} A{f(rx)},{f(ry)} 0 1 0 {f(cx + rx)},{f(cy)} "
        f"A{f(rx)},{f(ry)} 0 1 0 {f(cx - rx)},{f(cy)} Z"
    ), fill


def C(cx, cy, r, fill=False):
    return E(cx, cy, r, r, fill)


def Q(d, fill=False):
    return d, fill


FLOOR = L(6, 43, 42, 43)

ICONS = {
    # ---------- 自由重量 ----------
    "barbell": [L(4, 24, 44, 24), R(9, 14, 4, 20, 1.5, True), R(35, 14, 4, 20, 1.5, True),
                R(14, 17, 3, 14, 1, True), R(31, 17, 3, 14, 1, True)],
    "dumbbell": [L(14, 24, 34, 24), R(8, 15, 6, 18, 2, True), R(34, 15, 6, 18, 2, True),
                 R(4.5, 19, 3.5, 10, 1.5, True), R(40, 19, 3.5, 10, 1.5, True)],
    "adjustable_dumbbell": [L(16, 22, 32, 22), R(7, 13, 2.6, 18, 1), R(10.7, 13, 2.6, 18, 1),
                            R(14.4, 14.5, 2, 15, 1), R(31.6, 14.5, 2, 15, 1), R(34.7, 13, 2.6, 18, 1),
                            R(38.4, 13, 2.6, 18, 1), P([(4, 34), (6, 39), (42, 39), (44, 34)])],
    "kettlebell": [C(24, 30, 11), Q("M16,22.5 C14.5,9 33.5,9 32,22.5")],
    "plates": [C(24, 24, 17), C(24, 24, 11), C(24, 24, 3.5, True)],
    "ez_bar": [P([(4, 24), (13, 24), (16.5, 20), (20.5, 28), (24, 21), (27.5, 28), (31.5, 20), (35, 24), (44, 24)]),
               R(6.5, 16, 3, 16, 1, True), R(38.5, 16, 3, 16, 1, True)],
    "trap_bar": [P([(10, 24), (16, 13), (32, 13), (38, 24), (32, 35), (16, 35)], True), L(21, 19, 21, 29),
                 L(27, 19, 27, 29), L(4, 24, 10, 24), L(38, 24, 44, 24),
                 R(4, 18, 3, 12, 1, True), R(41, 18, 3, 12, 1, True)],
    # ---------- 架子与凳 ----------
    "power_rack": [L(12, 5, 12, 43), L(36, 5, 36, 43), L(12, 5, 36, 5), FLOOR, L(4, 17, 44, 17),
                   R(4.5, 11, 3, 12, 1, True), R(40.5, 11, 3, 12, 1, True), L(12, 31, 17, 31), L(36, 31, 31, 31)],
    "smith_machine": [L(14, 5, 14, 43), L(34, 5, 34, 43), L(10, 5, 38, 5), FLOOR, L(5, 23, 43, 23),
                      R(12, 19, 4, 8, 1, True), R(32, 19, 4, 8, 1, True),
                      R(5.5, 17, 3, 12, 1, True), R(39.5, 17, 3, 12, 1, True)],
    "flat_bench": [R(5, 18, 38, 7, 3.5), L(12, 25, 12, 38), L(36, 25, 36, 38), L(8, 38, 16, 38), L(32, 38, 40, 38)],
    "adjustable_bench": [R(21, 25, 21, 6, 3), Q("M19.5,26 L8,12.5 L12.5,8.5 L24,22"), L(25, 31, 25, 40),
                         L(38, 31, 38, 40), L(20, 40, 43, 40), L(21, 26, 15, 36)],
    "pullup_bar": [L(10, 9, 10, 43), L(38, 9, 38, 43), L(5, 13, 43, 13), L(6, 43, 14, 43), L(34, 43, 42, 43),
                   R(15, 11, 5, 4, 2, True), R(28, 11, 5, 4, 2, True)],
    "dip_station": [L(6, 17, 20, 17), L(28, 17, 42, 17), L(14, 17, 14, 41), L(34, 17, 34, 41),
                    L(14, 30, 34, 30), L(8, 41, 20, 41), L(28, 41, 40, 41)],
    "preacher_bench": [Q("M7,20 L25,12 L29,19 L11,27 Z"), R(27, 31, 14, 5, 2.5), L(20, 24, 20, 43),
                       L(34, 36, 34, 43), L(12, 43, 40, 43)],
    "roman_chair": [L(10, 39, 30, 17), Q("M27,11 L38,21 L35,24.5 L24,14.5 Z"), C(9, 32, 2.8), C(14, 37, 2.8),
                    L(30, 17, 34, 43), L(4, 43, 42, 43)],
    # ---------- 绳索与滑轮 ----------
    "cable_crossover": [R(4, 6, 7, 37, 1.5), R(37, 6, 7, 37, 1.5), L(11, 8, 37, 8), C(14, 13, 2.2, True),
                        C(34, 13, 2.2, True), L(14, 13, 21, 28), L(34, 13, 27, 28), C(21, 30, 2.4), C(27, 30, 2.4)],
    "lat_pulldown": [R(33, 4, 8, 39, 1.5), C(31, 8, 2.2, True), L(31, 8, 19, 15), P([(6, 18), (11, 15), (27, 15), (32, 18)]),
                     R(9, 32, 16, 4.5, 2.2), C(17, 26, 2.6), L(17, 36.5, 17, 43), L(6, 43, 44, 43)],
    "cable_row": [R(36, 8, 8, 35, 1.5), C(35, 36, 2.2, True), L(35, 36, 20, 30), L(18, 26, 18, 34),
                  R(4, 35, 22, 4.5, 2.2), L(27, 27, 30, 38), L(4, 43, 44, 43)],
    "single_cable": [R(19, 4, 10, 39, 1.5), C(24, 10, 2.2, True), L(24, 10, 12, 30), C(11, 32, 2.6),
                     L(21.5, 28, 26.5, 28), L(21.5, 32, 26.5, 32), L(21.5, 36, 26.5, 36), L(10, 43, 38, 43)],
    # ---------- 上肢器械 ----------
    "chest_press": [R(7, 8, 6, 24, 3), R(7, 32, 18, 5, 2.5), L(15, 37, 15, 43), L(4, 43, 44, 43),
                    L(15, 19, 31, 19), L(31, 13, 31, 25), L(31, 19, 40, 10), L(40, 6, 40, 43)],
    "pec_deck": [R(21, 7, 6, 25, 3), R(16, 32, 16, 5, 2.5), L(24, 37, 24, 43), L(10, 43, 38, 43),
                 R(5, 11, 5, 15, 2.5), R(38, 11, 5, 15, 2.5), L(10, 13, 21, 10), L(38, 13, 27, 10)],
    "shoulder_press": [R(21, 15, 6, 19, 3), R(15, 34, 18, 5, 2.5), L(24, 39, 24, 43), L(10, 43, 38, 43),
                       L(11, 6, 11, 14), L(37, 6, 37, 14), L(11, 10, 21, 18), L(37, 10, 27, 18)],
    "machine_row": [R(27, 10, 6, 17, 3), R(9, 31, 18, 5, 2.5), L(18, 36, 18, 43), L(6, 43, 44, 43),
                    L(33, 19, 39, 19), L(39, 14, 39, 24), L(42, 6, 42, 43), L(39, 19, 42, 12)],
    "bicep_curl_machine": [Q("M6,25 L24,17 L27,23.5 L9,31.5 Z"), R(23, 34, 16, 5, 2.5), L(31, 39, 31, 43),
                           L(8, 43, 42, 43), L(24, 20, 12, 10), C(11, 8.5, 2.6), C(24, 20, 1.6, True)],
    "tricep_machine": [R(9, 12, 6, 20, 3), R(9, 32, 18, 5, 2.5), L(18, 37, 18, 43), L(6, 43, 44, 43),
                       L(33, 20, 33, 32), L(33, 26, 40, 14), L(40, 6, 40, 43), L(18, 26, 33, 26)],
    "assisted_pullup": [L(10, 4, 10, 43), L(38, 4, 38, 43), L(10, 8, 38, 8), L(15, 8, 15, 14), L(33, 8, 33, 14),
                        R(17, 27, 14, 5, 2.5), L(24, 32, 24, 38), L(18, 38, 30, 38), L(6, 43, 42, 43)],
    # ---------- 下肢器械 ----------
    "leg_press": [L(4, 43, 44, 43), Q("M6,21 L11,37 L22,37"), L(14, 35, 34, 15),
                  Q("M31,6 L43,18 L39.5,21.5 L27.5,9.5 Z"), L(34, 15, 38, 43)],
    "hack_squat": [Q("M13,40 L27,8 L32,10 L18,42 Z"), R(28, 11, 7, 4, 2, True), L(6, 43, 42, 43),
                   L(22, 43, 38, 9), L(8, 40, 20, 40)],
    "leg_extension": [R(8, 9, 6, 21, 3), R(8, 30, 20, 5, 2.5), L(16, 35, 16, 43), L(6, 43, 26, 43),
                      L(28, 33, 34, 40), C(28, 33, 1.6, True), C(35, 40.5, 3)],
    "leg_curl": [R(4, 19, 30, 6, 3), L(9, 25, 9, 40), L(29, 25, 29, 40), L(5, 40, 33, 40),
                 L(34, 22, 40, 13), C(40.5, 11.5, 3), C(34, 22, 1.6, True)],
    "hip_abductor": [R(20, 11, 8, 19, 3), R(15, 30, 18, 5, 2.5), R(6, 20, 5, 16, 2.5), R(37, 20, 5, 16, 2.5),
                     L(11, 28, 15, 31), L(37, 28, 33, 31), L(24, 35, 24, 43), L(10, 43, 38, 43)],
    "hip_thrust": [R(4, 18, 16, 6, 3), L(8, 24, 8, 39), L(16, 24, 16, 39), C(33, 30, 9), C(33, 30, 2, True),
                   L(22, 30, 44, 30), L(4, 39, 44, 39)],
    "calf_raise": [L(36, 5, 36, 43), R(10, 10, 12, 5, 2.5), L(22, 12.5, 36, 12.5), R(10, 33, 14, 6, 1.5),
                   L(6, 43, 42, 43), L(17, 15, 17, 33)],
    # ---------- 功能训练 ----------
    "resistance_band": [R(5, 15, 38, 18, 9), R(11, 20, 26, 8, 4)],
    "trx": [C(24, 6, 2.6, True), L(24, 8, 14.5, 34), L(24, 8, 33.5, 34), R(10, 34, 9, 4, 2, True),
            R(29, 34, 9, 4, 2, True)],
    "medicine_ball": [C(24, 24, 17), Q("M11,13 C19,19.5 19,28.5 11,35"), Q("M37,13 C29,19.5 29,28.5 37,35")],
    "battle_rope": [R(38, 15, 6, 18, 1.5), Q("M4,18 C8,10 13,26 18,18 S28,10 33,18 L38,20"),
                    Q("M4,30 C8,22 13,38 18,30 S28,22 33,30 L38,28")],
    "plyo_box": [R(7, 18, 25, 25, 1.5), Q("M7,18 L15,9 L41,9 L32,18"), Q("M32,43 L41,34 L41,9")],
    "sled": [Q("M5,38 H36 Q43,38 43,31"), L(14, 38, 14, 16), L(28, 38, 28, 16), L(10, 16, 32, 16),
             C(21, 30, 5), C(21, 30, 1.4, True)],
    "ab_wheel": [C(24, 26, 11), C(24, 26, 3, True), R(4, 24, 9, 4, 2, True), R(35, 24, 9, 4, 2, True),
                 L(13, 26, 35, 26)],
    "yoga_mat": [R(4, 29, 26, 6, 1.5), C(34, 26, 9), C(34, 26, 4.5), C(34, 26, 1.2, True)],
    "foam_roller": [E(12, 24, 4.5, 11), L(12, 13, 37, 13), L(12, 35, 37, 35), Q("M37,13 A4.5,11 0 0 1 37,35"),
                    L(21, 17, 21, 31), L(29, 17, 29, 31)],
    "jump_rope": [R(6, 6, 5, 14, 2.5, True), R(37, 6, 5, 14, 2.5, True), Q("M8.5,20 C8.5,49 39.5,49 39.5,20")],
    # ---------- 有氧器械 ----------
    "treadmill": [R(4, 35, 35, 6, 3), L(34, 35, 40, 13), R(34, 8, 10, 5, 1.5), L(38, 19, 28, 21),
                  L(8, 41, 8, 44), L(34, 41, 34, 44)],
    "elliptical": [C(11, 33, 7), C(11, 33, 1.6, True), L(11, 33, 33, 37), R(30, 34.5, 9, 3.5, 1.7, True),
                   L(20, 35, 29, 8), L(26, 8, 33, 8), L(5, 43, 43, 43), L(37, 37, 40, 43)],
    "spin_bike": [C(12, 32, 8), C(12, 32, 1.8, True), L(15, 25, 13, 10), L(9, 10, 18, 10),
                  L(12, 32, 30, 36), L(30, 43, 32, 15), L(28, 14, 37, 14), L(5, 43, 42, 43)],
    "rowing_machine": [L(4, 37, 40, 37), R(15, 32, 9, 4, 1.8, True), C(37, 27, 7), C(37, 27, 1.6, True),
                       L(30, 29, 32, 37), L(30, 27, 24, 24), L(6, 37, 6, 43), L(40, 34, 40, 43), L(4, 43, 44, 43)],
    "stair_climber": [P([(6, 43), (6, 35), (14, 35), (14, 27), (22, 27), (22, 19), (30, 19), (30, 11), (36, 11)]),
                      L(40, 6, 40, 43), L(34, 6, 44, 6), L(4, 43, 44, 43)],
    "air_bike": [C(13, 30, 9), L(13, 21, 13, 39), L(4, 30, 22, 30), L(6.6, 23.6, 19.4, 36.4), L(19.4, 23.6, 6.6, 36.4),
                 L(13, 30, 30, 36), L(30, 43, 32, 15), L(28, 14, 37, 14), L(22, 32, 20, 9), L(17, 9, 24, 9),
                 L(5, 43, 42, 43)],
}


def vector_xml(shapes) -> str:
    paths = []
    for d, filled in shapes:
        if filled:
            paths.append(f'    <path android:fillColor="@android:color/white" android:pathData="{d}" />')
        else:
            paths.append(
                f'    <path android:strokeColor="@android:color/white" android:strokeWidth="{STROKE}" '
                f'android:strokeLineCap="round" android:strokeLineJoin="round" android:pathData="{d}" />'
            )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!-- 由 tools/gen_equipment_icons.py 生成，不要手改 -->\n'
        '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
        '    android:width="48dp" android:height="48dp"\n'
        '    android:viewportWidth="48" android:viewportHeight="48"\n'
        '    android:tint="?attr/colorControlNormal">\n'
        + "\n".join(paths) + "\n</vector>\n"
    )


def svg(shapes, color="#1A1917") -> str:
    parts = []
    for d, filled in shapes:
        if filled:
            parts.append(f'<path fill="{color}" d="{d}"/>')
        else:
            parts.append(f'<path fill="none" stroke="{color}" stroke-width="{STROKE}" '
                         f'stroke-linecap="round" stroke-linejoin="round" d="{d}"/>')
    return f'<svg viewBox="0 0 48 48" width="48" height="48">{"".join(parts)}</svg>'


def main() -> None:
    for name, shapes in ICONS.items():
        (OUT / f"eq_{name}.xml").write_text(vector_xml(shapes), encoding="utf-8")
    print(f"wrote {len(ICONS)} icons")
    if len(sys.argv) > 1:
        sys.path.insert(0, str(ROOT / "backend"))
        from app.equipment import CATEGORIES
        html = ['<html><head><meta charset="utf-8"></head><body style="font-family:sans-serif;background:#F6F5F2;margin:12px">']
        for cat, items in CATEGORIES:
            html.append(f"<h4 style='margin:10px 0 6px'>{cat}</h4><div style='display:flex;flex-wrap:wrap;gap:6px'>")
            for i, n in items:
                html.append(f"<div style='width:76px;background:#fff;border-radius:12px;padding:8px 4px;"
                            f"text-align:center'>{svg(ICONS.get(i, []))}<div style='font-size:11px'>{n}</div></div>")
            html.append("</div>")
        html.append("</body></html>")
        Path(sys.argv[1]).write_text("".join(html), encoding="utf-8")


if __name__ == "__main__":
    main()
