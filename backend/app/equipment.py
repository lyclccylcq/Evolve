"""器材目录。id 同时是 App 里图标的文件名（eq_<id>.xml）。"""
import re

CATEGORIES: list[tuple[str, list[tuple[str, str]]]] = [
    ("自由重量", [
        ("barbell", "杠铃"),
        ("dumbbell", "哑铃"),
        ("adjustable_dumbbell", "可调哑铃"),
        ("kettlebell", "壶铃"),
        ("plates", "杠铃片"),
        ("ez_bar", "曲杆"),
        ("trap_bar", "六角杠铃"),
    ]),
    ("架子与凳", [
        ("power_rack", "深蹲架"),
        ("smith_machine", "史密斯机"),
        ("flat_bench", "平板凳"),
        ("adjustable_bench", "可调训练凳"),
        ("pullup_bar", "引体向上杆"),
        ("dip_station", "双杠臂屈伸"),
        ("preacher_bench", "牧师凳"),
        ("roman_chair", "罗马椅"),
    ]),
    ("绳索与滑轮", [
        ("cable_crossover", "龙门架"),
        ("lat_pulldown", "高位下拉"),
        ("cable_row", "坐姿划船"),
        ("single_cable", "单滑轮"),
    ]),
    ("上肢器械", [
        ("chest_press", "坐姿推胸机"),
        ("pec_deck", "蝴蝶机"),
        ("shoulder_press", "推肩机"),
        ("machine_row", "器械划船"),
        ("bicep_curl_machine", "弯举机"),
        ("tricep_machine", "臂屈伸机"),
        ("assisted_pullup", "辅助引体机"),
    ]),
    ("下肢器械", [
        ("leg_press", "倒蹬机"),
        ("hack_squat", "哈克深蹲机"),
        ("leg_extension", "腿屈伸机"),
        ("leg_curl", "腿弯举机"),
        ("hip_abductor", "髋外展机"),
        ("hip_thrust", "臀推机"),
        ("calf_raise", "提踵机"),
    ]),
    ("功能训练", [
        ("resistance_band", "弹力带"),
        ("trx", "悬挂训练带"),
        ("medicine_ball", "药球"),
        ("battle_rope", "战绳"),
        ("plyo_box", "跳箱"),
        ("sled", "推雪橇"),
        ("ab_wheel", "健腹轮"),
        ("yoga_mat", "瑜伽垫"),
        ("foam_roller", "泡沫轴"),
        ("jump_rope", "跳绳"),
    ]),
    ("有氧器械", [
        ("treadmill", "跑步机"),
        ("elliptical", "椭圆机"),
        ("spin_bike", "动感单车"),
        ("rowing_machine", "划船机"),
        ("stair_climber", "爬楼机"),
        ("air_bike", "风阻单车"),
    ]),
]

BY_ID: dict[str, str] = {i: name for _, items in CATEGORIES for i, name in items}
CATEGORY_OF: dict[str, str] = {i: cat for cat, items in CATEGORIES for i, _ in items}


def current(selected: list[str], note: str, configured: bool) -> list[str] | None:
    """None means unspecified. Only explicit restrictions in a venue note narrow the list."""
    gear = set(selected) if selected or configured else None
    names = {**{v: k for k, v in BY_ID.items()}, "单杠": "pullup_bar", "训练凳": "adjustable_bench",
             "腿举机": "leg_press", "史密斯": "smith_machine", "单车": "spin_bike"}
    for clause in re.split(r'[。；;，,\n]', str(note or "")):
        if re.search(r'纯徒手|只能徒手|无器[材械]|没(?:有)?任何器[材械]', clause):
            gear = set()
            continue
        match = re.search(r'(只有|仅有|只能用|没有|缺少|不能用)(.+)', clause)
        if not match:
            continue
        text = match[2]
        items = set()
        for name in sorted(names, key=len, reverse=True):
            if name in text:
                items.add(names[name])
                text = text.replace(name, "")
        if 'dumbbell' in items and gear and 'adjustable_dumbbell' in gear:
            items.add('adjustable_dumbbell')
        if match[1] in ('只有', '仅有', '只能用') and (items or '徒手' in text):
            gear = items if gear is None else gear & items
        elif gear is not None:
            gear -= items
    return sorted(gear) if gear is not None else None

PRESETS: list[tuple[str, list[str]]] = [
    ("商业健身房", [i for i in BY_ID if i not in ("adjustable_dumbbell", "yoga_mat")]),
    ("家庭健身", [
        "dumbbell", "adjustable_dumbbell", "kettlebell", "adjustable_bench", "pullup_bar",
        "resistance_band", "ab_wheel", "yoga_mat", "foam_roller", "jump_rope",
    ]),
    ("徒手", ["pullup_bar", "yoga_mat", "jump_rope"]),
]


def catalog(selected: list[str]) -> dict:
    chosen = set(selected)
    return {
        "categories": [
            {"name": cat, "items": [{"id": i, "name": n, "selected": i in chosen} for i, n in items]}
            for cat, items in CATEGORIES
        ],
        "presets": [{"name": name, "ids": ids} for name, ids in PRESETS],
        "selected": [i for i in BY_ID if i in chosen],
    }


def describe(selected: list[str]) -> str:
    """给 AI 看的文字：按类别列出已选器材"""
    chosen = set(selected)
    lines = []
    for cat, items in CATEGORIES:
        names = [n for i, n in items if i in chosen]
        if names:
            lines.append(f"{cat}：{'、'.join(names)}")
    return "\n".join(lines)
