"""纯业务逻辑辅助函数（无 IO）。"""
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo


# 系统面向中文用户，所有对局日期都按北京时间理解（容器通常运行在 UTC）。
APP_TZ = ZoneInfo("Asia/Shanghai")

_DATE_FULL_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s].*)?$")
_DATE_CN_RE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日?$")
_DATE_COMPACT_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_DATE_MD_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})$")
_DATE_MD_CN_RE = re.compile(r"^(\d{1,2})月(\d{1,2})日?$")


def normalize_date(value, default: str | None = None) -> str | None:
    """把各种日期输入统一成 ``YYYY-MM-DD``。

    支持：
    - ``2026-12-13`` / ``2026/12/13`` / ``2026.12.13`` / ``2026年12月13日``
    - ISO 时间字符串，如 ``2026-12-13T16:00:00+08:00``
    - 紧凑日期 ``20261213``
    - 缺少年份的 ``12-13`` / ``12月13日``（按当年补全）
    - 时间戳（毫秒或秒），按北京时间换算

    无法解析时抛出 ``ValueError``；空值返回 ``default``。
    """
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"无法识别的日期：{value!r}")
    if isinstance(value, (int, float)):
        return _date_from_timestamp(float(value))

    s = str(value).strip()
    if not s:
        return default

    # 纯数字可能是时间戳（10/13 位），也可能是紧凑日期 20261213
    if re.fullmatch(r"\d{8,13}", s):
        if len(s) == 8:
            return _date_from_parts(int(s[:4]), int(s[4:6]), int(s[6:]))
        return _date_from_timestamp(float(s))

    m = _DATE_CN_RE.fullmatch(s)
    if m:
        return _date_from_parts(int(m[1]), int(m[2]), int(m[3]))

    m = _DATE_COMPACT_RE.fullmatch(s)
    if m:
        return _date_from_parts(int(m[1]), int(m[2]), int(m[3]))

    m = _DATE_FULL_RE.fullmatch(s)
    if m:
        return _date_from_parts(int(m[1]), int(m[2]), int(m[3]))

    m = _DATE_MD_CN_RE.fullmatch(s) or _DATE_MD_RE.fullmatch(s)
    if m:
        today = datetime.now(APP_TZ).date()
        return _date_from_parts(today.year, int(m[1]), int(m[2]))

    raise ValueError(f"无法识别的日期：{value!r}")


def _date_from_parts(year: int, month: int, day: int) -> str:
    try:
        return date(year, month, day).isoformat()
    except ValueError as exc:
        raise ValueError(f"无效日期：{year}-{month}-{day}") from exc


def _date_from_timestamp(value: float) -> str:
    # 13 位毫秒时间戳；10 位秒时间戳原样处理
    if abs(value) > 1e11:
        value /= 1000
    return datetime.fromtimestamp(value, APP_TZ).date().isoformat()


def today_str() -> str:
    """北京时间的今天（避免容器 UTC 时区在凌晨算成前一天）。"""
    return datetime.now(APP_TZ).date().isoformat()


def merge_duplicate_players(players: list[dict]) -> list[dict]:
    """同一结算单内合并同名列的玩家，累加其分数与对局字段。"""
    seen: dict[str, dict] = {}
    for p in players:
        name = p.get("name", "")
        if not name:
            continue
        if name in seen:
            seen[name]["win_points"] = seen[name].get("win_points", 0) + p.get("win_points", 0)
            seen[name]["landlord_count"] = seen[name].get("landlord_count", 0) + p.get("landlord_count", 0)
            seen[name]["landlord_win"] = seen[name].get("landlord_win", 0) + p.get("landlord_win", 0)
            seen[name]["farmer_count"] = seen[name].get("farmer_count", 0) + p.get("farmer_count", 0)
            seen[name]["farmer_win"] = seen[name].get("farmer_win", 0) + p.get("farmer_win", 0)
        else:
            seen[name] = dict(p)
    return list(seen.values())


def validate_session_zero(players: list[dict]) -> tuple[bool, float]:
    """校验一局总分是否为 0（误差 < 0.01）。返回 (是否合法, 总分)。"""
    total = sum(p.get("win_points", 0) for p in players)
    return abs(total) < 0.01, total
