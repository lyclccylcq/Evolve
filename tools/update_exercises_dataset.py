"""从 exercises-dataset 下载动作文字数据，生成后端用的精简版（只要文字，不要图片）。

https://github.com/hasaneyldrm/exercises-dataset
文字数据（名称、器材、肌群、分步说明）是 MIT 许可；图片和动图版权归 Gym visual，不能直接用，这里也不下载。
用法：python3 tools/update_exercises_dataset.py
"""
import json
import urllib.request
from pathlib import Path

SOURCE = "https://raw.githubusercontent.com/hasaneyldrm/exercises-dataset/main/data/exercises.json"
OUT = Path(__file__).resolve().parent.parent / "backend/app/data/exercises_dataset.json"


def main() -> None:
    with urllib.request.urlopen(SOURCE, timeout=120) as resp:
        data = json.load(resp)
    compact = [
        {
            # 在 Gym visual 网站上的商品编号是 id 后面加 13（例如 0001 → 000113），以后要买动图时用来对照
            "id": x["id"],
            "name": x["name"],
            "equipment": x.get("equipment") or "",
            "target": x.get("target") or "",
            "secondary": x.get("secondary_muscles") or [],
            # 只要英文：数据集里的中文是机器翻译，质量不如让 AI 按英文重新写
            "steps": (x.get("instruction_steps") or {}).get("en") or [],
        }
        for x in data
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(compact, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {len(compact)} exercises to {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
