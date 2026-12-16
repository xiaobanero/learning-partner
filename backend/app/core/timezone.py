from datetime import UTC, datetime
from zoneinfo import ZoneInfo


def now_utc() -> datetime:
    return datetime.now(UTC)


def timestamp() -> str:
    return now_utc().isoformat().replace("+00:00", "Z")


def to_local(dt: datetime, zone: str = "Asia/Shanghai") -> datetime:
    if dt.tzinfo is None:
        raise ValueError("需要带时区的时间")
    return dt.astimezone(ZoneInfo(zone))


def wechat_time(dt: datetime, zone: str = "Asia/Shanghai") -> str:
    return to_local(dt, zone).strftime("%Y-%m-%d %H:%M")
