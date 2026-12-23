"""动作指导：中文做法 + 真人示意图。

两个数据集：
- free-exercise-db（公共领域，870+ 个动作）：真人示意图和英文说明
- exercises-dataset（文字部分 MIT 许可，1300+ 个动作）：器械类更全，有目标肌群和英文分步说明；
  它的图片和动图版权归 Gym visual，没有用
第一次查询某个动作时：
1. 让 AI 在两个数据集里分别找出同一个动作（free-exercise-db 里找不到就没有图片）
2. 参考两边的英文说明和肌群，让 AI 写中文的步骤、要点和常见错误
3. exercises-dataset 里找到了的话，顺便用它的肌群数据更新这个动作的肌群分类
结果缓存在 exercise_guide 表里，图片第一次用到时从 GitHub 下载并缓存在服务器上。
"""
import json
import logging
import threading
import urllib.request
from functools import lru_cache
from pathlib import Path

from .db import DB_PATH, connect, current_path

log = logging.getLogger("evolve.guides")

DATASET = Path(__file__).parent / "data" / "exercise_db.json"
REFERENCE = Path(__file__).parent / "data" / "exercises_dataset.json"
IMAGE_SOURCE = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises/{id}/{index}.jpg"
IMAGE_DIR = Path(DB_PATH).resolve().parent / "exercise_images"
SOURCE_NOTE = "图片来自 free-exercise-db（公共领域）"

# 同一个动作同时只生成一次
_locks: dict[tuple[str, str], threading.Lock] = {}
_locks_guard = threading.Lock()


@lru_cache(maxsize=1)
def dataset() -> dict[str, dict]:
    return {x["id"]: x for x in json.loads(DATASET.read_text(encoding="utf-8"))}


@lru_cache(maxsize=1)
def reference() -> list[dict]:
    return json.loads(REFERENCE.read_text(encoding="utf-8"))


def _catalog_text() -> str:
    """给 AI 选择用的目录：编号|名称|器械"""
    return "\n".join(f"{i}|{x['name']}|{x['equipment'] or '-'}" for i, x in enumerate(dataset().values()))


def _reference_text() -> str:
    return "\n".join(f"{i}|{x['name']}|{x['equipment'] or '-'}" for i, x in enumerate(reference()))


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


def _current(guide: dict | None) -> bool:
    # 1.11 以前生成的指导没有参考 exercises-dataset（没有 ref_id 字段），下次打开时重新生成一次
    return guide is not None and "ref_id" in guide


def get_guide(name: str, refresh: bool = False) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("动作名称不能为空")
    cached = get_cached(name)
    if not refresh and _current(cached):
        return cached
    with _locks_guard:
        lock = _locks.setdefault((current_path(), name), threading.Lock())
    with lock:
        cached = get_cached(name)
        if not refresh and _current(cached):
            return cached
        try:
            guide = _generate(name)
        except Exception:
            # 旧版指导升级失败（AI 次数用完等）时照样显示旧的；用户主动要求重新生成时才报错
            if cached and not refresh:
                log.warning("guide upgrade failed; cached guidance retained")
                return cached
            raise
        _save(name, guide)
        return guide


def _pick(items: list, index: int | None):
    return items[index] if index is not None and 0 <= index < len(items) else None


def _generate(name: str) -> dict:
    from . import ai, muscles  # 避免循环引用

    photo_index, ref_index = ai.match_exercise(name, _catalog_text(), _reference_text())
    source = _pick(list(dataset().values()), photo_index)
    ref = _pick(reference(), ref_index)
    content = ai.write_exercise_guide(name, source, ref)
    if ref:
        muscles.save_reference(name, ref["target"], ref["secondary"])
    guide = {
        "name": name,
        "source_id": source["id"] if source else None,
        "source_name": source["name"] if source else None,
        # exercises-dataset 里对应的动作（Gym visual 商品编号是 ref_id 加 13，以后买动图时用）
        "ref_id": ref["id"] if ref else None,
        "ref_name": ref["name"] if ref else None,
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
