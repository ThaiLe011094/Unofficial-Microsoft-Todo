from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tzlocal import get_localzone_name


def local_timezone_name() -> str:
    return get_localzone_name()


def _zone(name: str) -> ZoneInfo | None:
    if name.upper() == "UTC":
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None  # e.g. a Windows zone name ("SE Asia Standard Time")


def _parse_naive(value: str) -> datetime:
    # Graph uses 7 fractional digits ("...T17:00:00.0000000"); datetime handles at most 6.
    return datetime.fromisoformat(value.rstrip("Z")[:26])


def build_due_date_time(date_str: str, tz_name: str | None = None) -> dict:
    """Build a Graph `dateTimeTimeZone` object for midnight local time on a YYYY-MM-DD date,
    which is how the official Microsoft To Do apps store due dates."""
    return {
        "dateTime": f"{date_str}T00:00:00.0000000",
        "timeZone": tz_name or local_timezone_name(),
    }


def parse_due_date_time(obj: dict | None, local_tz_name: str | None = None) -> str | None:
    """The YYYY-MM-DD due date as the user sees it. Graph returns due dates in UTC, so a
    task due Dec 17 in UTC+7 comes back as "Dec 16 17:00 UTC" and must be converted to the
    local zone before taking the date."""
    if not obj or not obj.get("dateTime"):
        return None
    raw = obj["dateTime"]
    source_zone = _zone(obj.get("timeZone") or "UTC")
    target_zone = _zone(local_tz_name or local_timezone_name())
    if source_zone is None or target_zone is None:
        return raw[:10]
    return _parse_naive(raw).replace(tzinfo=source_zone).astimezone(target_zone).date().isoformat()


def parse_graph_timestamp(value: str | dict | None) -> str | None:
    """Normalize a Graph timestamp - either an ISO string (createdDateTime) or a
    dateTimeTimeZone object (completedDateTime) - to a UTC ISO-8601 string."""
    if not value:
        return None
    if isinstance(value, dict):
        raw, zone = value.get("dateTime"), _zone(value.get("timeZone") or "UTC")
        if not raw:
            return None
    else:
        raw, zone = value, ZoneInfo("UTC")
    parsed = _parse_naive(raw).replace(tzinfo=zone or ZoneInfo("UTC"))
    return parsed.astimezone(UTC).isoformat()


def parse_task_notes(body: dict | None) -> str | None:
    if not body:
        return None
    return (body.get("content") or "").strip() or None


def build_task_payload(
    title: str,
    notes: str | None = None,
    due_date: str | None = None,
    status: str = "notStarted",
    importance: str = "normal",
    *,
    for_update: bool = False,
) -> dict:
    """Build a Graph todoTask payload. Updates send every field this app manages
    (explicit empty note / null due date included) so clearing a value in the app also
    clears it in Microsoft To Do; creates only send what's set."""
    payload: dict = {"title": title, "status": status, "importance": importance}

    if notes or for_update:
        payload["body"] = {"content": notes or "", "contentType": "text"}

    if due_date:
        payload["dueDateTime"] = build_due_date_time(due_date)
    elif for_update:
        payload["dueDateTime"] = None

    return payload
