"""业务时间：按用户设备的时区算「今天」。

每个请求在 require_user 里绑定一次时区和这个请求的「现在」（ContextVar），线程池和后台任务会继承，
不同用户的请求互不影响，也不改进程的 TZ。没有绑定时（启动、命令行）用默认时区。

时间戳约定：新写入的时间戳（完成训练、记录组、聊天、取消）是带时区偏移的绝对时间，
例如「2026-10-30T22:05:00+11:00」，换了时区也能正确比较、相减。
旧数据是「YYYY-MM-DD HH:MM:SS」，当时按服务器本地时间写的：读的时候按服务器本地时间解释成绝对时间，
不按用户时区平移，也不改写数据库里的旧值。比较、计算时长都先用 parse_instant 转成绝对时间。
"""
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# 旧版 App 不发时区，用户也没保存过时区时按这个算（兼容原来部署的服务器时区）
DEFAULT_TZ = "Australia/Sydney"

_zone: ContextVar[ZoneInfo | None] = ContextVar("evolve_zone", default=None)
_now: ContextVar[datetime | None] = ContextVar("evolve_now", default=None)

_ZONE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)*$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_zone(name: str) -> ZoneInfo:
    """IANA 时区名，例如 Australia/Sydney；无效时 ValueError"""
    name = (name or "").strip()
    if not name or len(name) > 64 or not _ZONE_NAME.match(name):
        raise ValueError(f"无效的时区 {name!r}")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(f"无效的时区 {name!r}") from None


def bind(zone: ZoneInfo, now: datetime | None = None) -> None:
    """之后这个请求（包括它的线程池和后台任务）里的业务日期都按 zone 和这个固定的「现在」算"""
    _zone.set(zone)
    _now.set(now.astimezone(zone) if now else datetime.now(zone))


@contextmanager
def using(zone: ZoneInfo | str, now: datetime | None = None):
    """临时绑定（测试、命令行）"""
    zone = parse_zone(zone) if isinstance(zone, str) else zone
    tokens = (_zone.set(zone), _now.set(now.astimezone(zone) if now else datetime.now(zone)))
    try:
        yield
    finally:
        _now.reset(tokens[1])
        _zone.reset(tokens[0])


def zone() -> ZoneInfo:
    return _zone.get() or ZoneInfo(DEFAULT_TZ)


def now() -> datetime:
    """带时区的当前时间；请求里是绑定时的那个固定时间"""
    return _now.get() or datetime.now(zone())


def today() -> date:
    return now().date()


def stamp(value: datetime | None = None) -> str:
    """新写入的时间戳：带偏移的绝对时间（按用户时区显示）"""
    return (value or now()).astimezone(zone()).isoformat(timespec="seconds")


def parse_instant(text: str | None) -> datetime | None:
    """时间戳 → 带时区的绝对时间。带偏移的直接用；旧的无偏移时间戳按服务器本地时间解释"""
    if not text:
        return None
    try:
        value = datetime.fromisoformat(str(text).strip().replace(" ", "T", 1))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.astimezone()  # 无时区：Python 按服务器（进程）本地时间解释，和旧数据写入时一致
    return value


def parse_day(value) -> str:
    """校验 YYYY-MM-DD，返回规范的日期字符串"""
    text = str(value or "").strip()
    if not _DAY.match(text):
        raise ValueError(f"日期必须是 YYYY-MM-DD：{text!r}")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise ValueError(f"日期无效：{text!r}") from None
