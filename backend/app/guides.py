"""动作指导：中文做法 + 真人示意图。

图片和英文说明来自 free-exercise-db（公共领域）。第一次查询某个动作时：
1. 让 AI 从数据集里找出同一个动作（找不到就没有图片）
2. 参考数据集里的英文说明，让 AI 写中文的步骤、要点和常见错误
结果缓存在 exercise_guide 表里，图片第一次用到时从 GitHub 下载并缓存在服务器上。
"""
import json
import logging
import threading
import urllib.request
from functools import lru_cache
from pathlib import Path

from .db import DB_PATH, connect

log = logging.getLogger("evolve.guides")

DATASET = Path(__file__).parent / "data" / "exercise_db.json"
IMAGE_SOURCE = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises/{id}/{index}.jpg"
IMAGE_DIR = Path(DB_PATH).resolve().parent / "exercise_images"
SOURCE_NOTE = "图片来自 free-exercise-db（公共领域）"

# 同一个动作同时只生成一次
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


@lru_cache(maxsize=1)
def dataset() -> dict[str, dict]:
    return {x["id"]: x for x in json.loads(DATASET.read_text(encoding="utf-8"))}


def _catalog_text() -> str:
    """给 AI 选择用的目录：编号|名称|器械"""
    return "\n".join(f"{i}|{x['name']}|{x['equipment'] or '-'}" for i, x in enumerate(dataset().values()))


def get_cached(name: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT content FROM exercise_guide WHERE name = ?", (name,)).fetchone()
    return json.loads(row["content"]) if row else None


def _save(name: str, guide: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO exercise_guide (name, source_id, content) VALUES (?, ?, ?)",
            (name, guide.get("source_id"), json.dumps(guide, ensure_ascii=False)),
        )


def get_guide(name: str, refresh: bool = False) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("动作名称不能为空")
    if not refresh and (cached := get_cached(name)):
        return cached
    with _locks_guard:
        lock = _locks.setdefault(name, threading.Lock())
    with lock:
        if not refresh and (cached := get_cached(name)):
            return cached
        guide = _generate(name)
        _save(name, guide)
        return guide


def _generate(name: str) -> dict:
    from . import ai  # 避免循环引用

    items = list(dataset().values())
    match = ai.match_exercise(name, _catalog_text())
    source = items[match] if match is not None and 0 <= match < len(items) else None
    content = ai.write_exercise_guide(name, source)
    guide = {
        "name": name,
        "source_id": source["id"] if source else None,
        "source_name": source["name"] if source else None,
        "images": [f"{source['id']}/{i}" for i in range(source["images"])] if source else [],
        "image_note": SOURCE_NOTE if source and source["images"] else "",
        **content,
    }
    return guide


def image_path(exercise_id: str, index: int) -> Path:
    """返回本地缓存的图片路径，没有就先下载。只允许数据集里存在的动作。"""
    item = dataset().get(exercise_id)
    if not item or not 0 <= index < item["images"]:
        raise KeyError(f"没有这张图片 {exercise_id}/{index}")
    path = IMAGE_DIR / exercise_id / f"{index}.jpg"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        url = IMAGE_SOURCE.format(id=exercise_id, index=index)
        with urllib.request.urlopen(url, timeout=20) as resp:
            data = resp.read()
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path
