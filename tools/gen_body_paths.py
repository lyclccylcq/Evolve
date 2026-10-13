"""从 MuscleMap（MIT）生成人体肌群图用的路径数据：app/src/main/assets/body_paths.json。

https://github.com/melihcolpan/MuscleMap
MuscleMap 是 iOS 的库，人体轮廓以 SVG 路径字符串写在 Swift 源文件里，这里把它们转成 JSON，图形本身不改。
输出：{"male": {"front": {"vb": [x, y, w, h], "parts": {"chest": ["M…", …], …}}, "back": …}, "female": …}

和 MuscleMap 默认的画法一样（hideSubGroups）：
- 不要细分部位（上胸 / 下胸、内外侧股四头、前后束三角肌、上下斜方肌、髋屈肌、前锯肌等），它们叠在整块肌肉上，
  App 的肌群统计也只到整块肌肉
- 菱形肌只在单独高亮时才叠加显示，不要
- 脚踝、内收肌、脖子虽然算细分部位，但一直显示，保留
用法：python3 tools/gen_body_paths.py
"""
import json
import re
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/melihcolpan/MuscleMap/main/Sources/MuscleMap/Data/"
FILES = {
    ("male", "front"): "MaleFrontPaths.swift",
    ("male", "back"): "MaleBackPaths.swift",
    ("female", "front"): "FemaleFrontPaths.swift",
    ("female", "back"): "FemaleBackPaths.swift",
}
OUT = Path(__file__).resolve().parent.parent / "app/src/main/assets/body_paths.json"

SKIP = {
    "upperChest", "lowerChest", "innerQuad", "outerQuad", "upperAbs", "lowerAbs",
    "frontDeltoid", "rearDeltoid", "upperTrapezius", "lowerTrapezius", "hipFlexors", "serratus",
    "rhomboids",
}


# 每个命令一组参数的个数；弧线（a）第 4、5 个是只占一个字符的标志位
_ARGS = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "t": 2, "a": 7, "z": 0}
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def normalize(d: str) -> str:
    """把路径重新写成每个数字之间都有空格的形式。原数据里弧线的两个标志位常常连写（"0 01-.19" 表示 0、1、-0.19），
    安卓的 PathParser 认不出来会直接报错；图形不变"""
    out: list[str] = []
    i, n = 0, len(d)

    def skip(i: int) -> int:
        while i < n and d[i] in " ,\t\n":
            i += 1
        return i

    i = skip(i)
    while i < n:
        cmd = d[i]
        if cmd.lower() not in _ARGS:
            raise ValueError(f"unexpected {cmd!r} at {i} in {d[:40]}…")
        i += 1
        out.append(cmd)
        count = _ARGS[cmd.lower()]
        while count:
            i = skip(i)
            if i >= n or d[i].lower() in _ARGS:
                break  # 下一个命令
            group = []
            for k in range(count):
                i = skip(i)
                if cmd.lower() == "a" and k in (3, 4):
                    if d[i] not in "01":
                        raise ValueError(f"bad arc flag {d[i]!r} in {d[:40]}…")
                    group.append(d[i])
                    i += 1
                else:
                    m = _NUM.match(d, i)
                    if not m:
                        raise ValueError(f"expected number at {i} in {d[:40]}…")
                    group.append(m.group())
                    i = m.end()
            out.append(" ".join(group))
        i = skip(i)
    return " ".join(out)


def fetch(name: str) -> str:
    with urllib.request.urlopen(BASE + name, timeout=60) as resp:
        return resp.read().decode("utf-8")


def kebab(slug: str) -> str:
    return re.sub(r"(?<!^)([A-Z])", lambda m: "-" + m.group(1).lower(), slug)


def view_boxes(source: str) -> dict:
    """BodyPathData.swift 里的 static let maleFront = BodyViewBox(origin: CGPoint(x: 0, y: 95), size: CGSize(width: 727, height: 1280))"""
    boxes = {}
    pattern = (r"static let (\w+) = BodyViewBox\(\s*origin: CGPoint\(x: ([\d.]+), y: ([\d.]+)\),\s*"
               r"size: CGSize\(width: ([\d.]+), height: ([\d.]+)\)")
    for name, x, y, w, h in re.findall(pattern, source):
        gender, side = re.match(r"(male|female)(Front|Back)", name).groups()
        boxes[(gender, side.lower())] = [float(x), float(y), float(w), float(h)]
    return boxes


def parts(source: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    # 每个 BodyPartPathData( slug: .chest, common: [...], left: [...], right: [...] )
    for block in re.split(r"BodyPartPathData\(", source)[1:]:
        slug = re.search(r"slug:\s*\.(\w+)", block).group(1)
        if slug in SKIP:
            continue
        paths = re.findall(r'"([Mm][^"]+)"', block)  # 女体的路径多数以小写 m 开头
        out.setdefault(kebab(slug), []).extend(normalize(p) for p in paths)
    return out


def main() -> None:
    boxes = view_boxes(fetch("BodyPathData.swift"))
    data: dict = {}
    for (gender, side), name in FILES.items():
        data.setdefault(gender, {})[side] = {"vb": boxes[(gender, side)], "parts": parts(fetch(name))}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    for gender, sides in data.items():
        for side, v in sides.items():
            print(gender, side, v["vb"], sorted(v["parts"]))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
