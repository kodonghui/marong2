"""Periodic app-owned synchronization of selected chat records to Sheets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Iterable


GUIDE_TAB = "앱 읽는 법"
DATA_TABS = ("대화", "임베딩", "들어간 기억", "요약·메모", "통화 세션")


class StateError(ValueError):
    """The saved scope cannot safely be reused."""


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime
    label: str


def _next_month(value: datetime) -> datetime:
    year, month = (value.year + 1, 1) if value.month == 12 else (value.year, value.month + 1)
    return value.replace(year=year, month=month, day=1, hour=0, minute=0, second=0, microsecond=0)


def periods_since(since: datetime, until: datetime) -> list[Period]:
    """Return consecutive ``[start, end)`` periods from ``since`` through ``until``."""
    if since.tzinfo is None or until.tzinfo is None:
        raise ValueError("sheet periods require timezone-aware datetimes")
    if until < since:
        raise ValueError("MARONG_SHEET_SINCE is later than the requested end")
    periods = []
    start = since
    first_month_start = since.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    first_partial = since != first_month_start
    while start <= until:
        end = _next_month(start)
        label = start.strftime("%Y-%m-%d~") if not periods and first_partial else start.strftime("%Y-%m")
        periods.append(Period(start, end, label))
        start = end
    return periods


def period_for(periods: Iterable[Period], value: datetime) -> Period:
    for period in periods:
        if period.start <= value < period.end:
            return period
    raise ValueError("time is outside configured sheet periods")


def sheet_tab_name(base: str, period: Period | None = None) -> str:
    if base == "읽는 법":
        return GUIDE_TAB
    if base not in DATA_TABS or period is None:
        raise ValueError("unsupported sheet tab")
    return f"앱 {base} {period.label}"


def rename_tabs(tabs: list[dict], period: Period) -> list[dict]:
    renamed = []
    for item in tabs:
        if item["name"] == "친구·공유":
            continue
        if item["name"] != "대화" and item["name"] != "읽는 법" and not item["rows"]:
            continue
        renamed.append({**item, "name": sheet_tab_name(item["name"], period)})
    return renamed


def validate_app_tabs(tabs: Iterable[dict]) -> None:
    invalid = [item.get("name") for item in tabs if not isinstance(item.get("name"), str)
               or not item["name"].startswith("앱 ")]
    if invalid:
        raise ValueError("refusing to send a non-app tab")


def tab_hash(item: dict) -> str:
    raw = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def changed_tabs(tabs: list[dict], saved_hashes: dict[str, str], *, force=()) -> tuple[list[dict], dict[str, str]]:
    validate_app_tabs(tabs)
    forced = set(force)
    hashes = {item["name"]: tab_hash(item) for item in tabs}
    selected = [item for item in tabs if item["name"] == GUIDE_TAB or item["name"] in forced
                or hashes[item["name"]] != saved_hashes.get(item["name"])]
    return selected, hashes


def message_ids(item: dict) -> list[int]:
    if not item["name"].startswith("앱 대화 "):
        return []
    return sorted(row[0] for row in item["rows"] if row and isinstance(row[0], int))


def missing_message_ids(sent: Iterable[int], existing: Iterable[int]) -> list[int]:
    return sorted(set(sent) - set(existing))


def empty_state(friend_ids: Iterable[int]) -> dict:
    return {"version": 1, "friend_ids": sorted(set(friend_ids)), "tab_periods": {}, "periods": {}}


def load_state(path: Path, friend_ids: Iterable[int], tab_periods: dict[str, str]) -> tuple[dict, bool]:
    expected_friends = sorted(set(friend_ids))
    if not path.exists():
        state = empty_state(expected_friends)
        state["tab_periods"] = dict(tab_periods)
        return state, True
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StateError("state") from exc
    if not isinstance(state, dict) or state.get("version") != 1:
        raise StateError("state")
    if state.get("friend_ids") != expected_friends:
        raise StateError("scope")
    saved_tabs = state.get("tab_periods")
    if not isinstance(saved_tabs, dict):
        raise StateError("state")
    for name, start in tab_periods.items():
        if name in saved_tabs and saved_tabs[name] != start:
            raise StateError("scope")
    state.setdefault("periods", {})
    state["tab_periods"] = {**saved_tabs, **tab_periods}
    return state, False


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    data = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def ended_period_due(period_state: dict, period: Period, now: datetime) -> bool:
    if period.end > now:
        return False
    checked = period_state.get("checked_day")
    if checked is None:
        return True
    return checked < now.date().isoformat() and now.timetz().replace(tzinfo=None) >= time(4)
