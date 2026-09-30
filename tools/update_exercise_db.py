"""从 free-exercise-db（公共领域，The Unlicense）下载动作数据集，生成后端用的精简版。

https://github.com/yuhonas/free-exercise-db
用法：python3 tools/update_exercise_db.py
"""
import json
import urllib.request
from pathlib import Path

SOURCE = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/dist/exercises.json"
OUT = Path(__file__).resolve().parent.parent / "backend/app/data/exercise_db.json"


def main() -> None:
    with urllib.request.urlopen(SOURCE, timeout=60) as resp:
        data = json.load(resp)
    compact = [
        {
            "id": x["id"],
            "name": x["name"],
            "equipment": x.get("equipment"),
            "category": x.get("category"),
            "primary": x.get("primaryMuscles") or [],
            "secondary": x.get("secondaryMuscles") or [],
            "instructions": x.get("instructions") or [],
            # 图片固定是 <id>/0.jpg（起始姿势）和 <id>/1.jpg（结束姿势）
            "images": len(x.get("images") or []),
        }
        for x in data
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(compact, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {len(compact)} exercises to {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
