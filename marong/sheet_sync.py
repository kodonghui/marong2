"""Periodic app-owned synchronization of selected chat records to Sheets."""

from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, time
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time as clock
from typing import Iterable
from zoneinfo import ZoneInfo

import httpx
import psycopg
from psycopg.rows import dict_row

from marong import report_tabs
from marong.config import load_dotenv
from marong.room_scope import writing_room


GUIDE_TAB = "앱 읽는 법"
DATA_TABS = ("대화", "임베딩", "들어간 기억", "요약·메모", "통화 세션")
SHEET_URL = re.compile(r"^https://script\.google\.com/macros/s/[^/]+/exec$")
TRANSIENT_STATUS = {429, 500, 502, 503, 504}
log = logging.getLogger(__name__)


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


def rename_tabs(tabs: list[dict], period: Period, *, include_empty=()) -> list[dict]:
    include_empty = set(include_empty)
    renamed = []
    for item in tabs:
        if item["name"] == "친구·공유":
            continue
        name = sheet_tab_name(item["name"], period)
        if item["name"] != "대화" and item["name"] != "읽는 법" and not item["rows"] and name not in include_empty:
            continue
        renamed.append({**item, "name": name})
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


def scoped_message_ids(connection, ids: Iterable[int], friend_ids: Iterable[int]) -> list[int]:
    """Return old IDs that still belong to the configured app-owned rooms."""
    ids = sorted(set(ids))
    if not ids:
        return []
    rows = connection.execute(
        "SELECT m.id FROM marong.messages m JOIN marong.rooms r ON r.room_key=m.room_key "
        "WHERE m.id = ANY(%s) AND r.owner_friend_id = ANY(%s) AND " + writing_room("r"),
        (ids, sorted(set(friend_ids))),
    ).fetchall()
    return sorted(row["id"] for row in rows)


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
    checked = period_state.get("ended_checked_day")
    if checked is None:
        return True
    return checked < now.date().isoformat() and now.timetz().replace(tzinfo=None) >= time(4)


def failure_delay(streak: int) -> int:
    return (300, 600, 1200, 1800)[min(max(streak, 1) - 1, 3)]


def poll_failure_delay(streak: int) -> int:
    return (60, 120, 240, 300)[min(max(streak, 1) - 1, 3)]


@dataclass(frozen=True)
class SheetConfig:
    mode: str
    url: str
    friend_ids: tuple[int, ...]
    since: datetime | None
    state_path: Path
    reason: str | None = None

    @classmethod
    def from_env(cls, env=os.environ) -> "SheetConfig":
        mode = (env.get("MARONG_SHEET") or "0").strip()
        state_path = Path(env.get("STATE_DIRECTORY") or ".") / "sheet-sync.json"
        if mode in ("", "0"):
            return cls("0", "", (), None, state_path)
        if mode not in ("guide", "1"):
            return cls("0", "", (), None, state_path, "mode")
        url = (env.get("SHEET_URL") or "").strip()
        if not SHEET_URL.fullmatch(url):
            return cls("0", "", (), None, state_path, "url")
        try:
            friend_ids = tuple(sorted({int(value) for value in (env.get("MARONG_SHEET_FRIENDS") or "").split()}))
        except ValueError:
            return cls("0", "", (), None, state_path, "friends")
        if not friend_ids:
            return cls("0", "", (), None, state_path, "friends")
        try:
            since = datetime.fromisoformat((env.get("MARONG_SHEET_SINCE") or "").strip())
        except ValueError:
            return cls("0", "", (), None, state_path, "since")
        if since.tzinfo is None:
            return cls("0", "", (), None, state_path, "since")
        since = since.astimezone(ZoneInfo("Asia/Seoul"))
        return cls(mode, url, friend_ids, since, state_path)

    @classmethod
    def from_dry_run_env(cls, env=os.environ) -> "SheetConfig":
        state_path = Path(env.get("STATE_DIRECTORY") or ".") / "sheet-sync.json"
        try:
            friend_ids = tuple(sorted({int(value) for value in (env.get("MARONG_SHEET_FRIENDS") or "").split()}))
        except ValueError:
            return cls("0", "", (), None, state_path, "friends")
        if not friend_ids:
            return cls("0", "", (), None, state_path, "friends")
        try:
            since = datetime.fromisoformat((env.get("MARONG_SHEET_SINCE") or "").strip())
        except ValueError:
            return cls("0", "", (), None, state_path, "since")
        if since.tzinfo is None:
            return cls("0", "", (), None, state_path, "since")
        since = since.astimezone(ZoneInfo("Asia/Seoul"))
        return cls("0", "", friend_ids, since, state_path)

    @property
    def enabled(self) -> bool:
        return self.mode in ("guide", "1") and self.reason is None


@dataclass
class Snapshot:
    tabs: list[dict]
    state: dict
    rows: int
    calls_skipped_name: bool = False


class SheetSync:
    """Own the one in-process poll/build/send sequence."""

    def __init__(self, database_url: str, config: SheetConfig | None = None, *, client=None,
                 now=None, sleep=asyncio.sleep, snapshot_builder=None):
        self.database_url = database_url
        self.config = config or SheetConfig.from_env()
        self._client = client
        self._owns_client = client is None
        self._now = now or (lambda: datetime.now(ZoneInfo("Asia/Seoul")))
        self._sleep = sleep
        self._snapshot_builder = snapshot_builder or self._build_snapshot
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sheet-sync")
        self._connection = None
        self._closed = False
        self._pending_asked = False
        self._start_pending = True
        self._failure_streak = 0
        self._poll_streak = 0
        self._last_missing_log = 0.0

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def _connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=5,
                               options="-c statement_timeout=5000")

    def _build_snapshot(self, now: datetime, force: bool) -> Snapshot:
        periods = periods_since(self.config.since, now)
        current = period_for(periods, now)
        tab_periods = {sheet_tab_name(base, period): period.start.isoformat()
                       for period in periods for base in DATA_TABS}
        state, first = load_state(self.config.state_path, self.config.friend_ids, tab_periods)
        due = [period for period in periods if period == current
               or ended_period_due(state["periods"].get(period.start.isoformat(), {}), period, now)]
        selected_tabs = []
        total_rows = 0
        calls_skipped = False
        with self._connect() as connection:
            self._connection = connection
            connection.read_only = True
            try:
                found = connection.execute("SELECT id FROM marong.friends WHERE id = ANY(%s)",
                                           (list(self.config.friend_ids),)).fetchall()
                if sorted(row["id"] for row in found) != list(self.config.friend_ids):
                    raise StateError("friends")
                for period in due:
                    tabs, counts = report_tabs.build(
                        connection, period.start, min(period.end, now), now.tzinfo, now=now, vectors=False,
                        friend_ids=set(self.config.friend_ids), include_friends=False)
                    calls_skipped = calls_skipped or counts.get("calls_skipped_name", False)
                    period_key = period.start.isoformat()
                    saved = state["periods"].get(period_key, {})
                    renamed = rename_tabs(tabs, period, include_empty=saved.get("hashes", {}))
                    guide = next(item for item in renamed if item["name"] == GUIDE_TAB)
                    data_tabs = [item for item in renamed if item["name"] != GUIDE_TAB]
                    if period == current and not any(item["name"] == GUIDE_TAB for item in selected_tabs):
                        selected_tabs.append(guide)
                    old_ids = saved.get("message_ids", [])
                    existing = scoped_message_ids(connection, old_ids, self.config.friend_ids)
                    missing = missing_message_ids(old_ids, existing)
                    if missing:
                        now_mono = clock.monotonic()
                        if not self._last_missing_log or now_mono - self._last_missing_log >= 3600:
                            log.warning("sheet_blocked reason=missing_rows count=%s", len(missing))
                            self._last_missing_log = now_mono
                        if period == current:
                            guide["rows"] = [
                                ([f"갱신 막힘: 사라진 글 {len(missing)}개를 확인해야 합니다"]
                                 if row and isinstance(row[0], str) and row[0].startswith("마지막 갱신:") else row)
                                for row in guide["rows"]
                            ]
                        continue
                    forced = ([item["name"] for item in data_tabs]
                              if first or (force and period == current) else [])
                    changed, hashes = changed_tabs(data_tabs, saved.get("hashes", {}), force=forced)
                    if self.config.mode == "1":
                        selected_tabs.extend(changed)
                    talk = next((item for item in data_tabs if item["name"].startswith("앱 대화 ")), None)
                    if self.config.mode == "1":
                        period_state = {
                            "end": period.end.isoformat(),
                            "message_ids": message_ids(talk) if talk else [],
                            "hashes": {**saved.get("hashes", {}), **hashes},
                        }
                        if period.end <= now:
                            period_state["ended_checked_day"] = now.date().isoformat()
                        elif saved.get("ended_checked_day"):
                            period_state["ended_checked_day"] = saved["ended_checked_day"]
                        state["periods"][period_key] = period_state
            finally:
                self._connection = None
        validate_app_tabs(selected_tabs)
        total_rows = sum(len(item["rows"]) for item in selected_tabs)
        return Snapshot(selected_tabs, state, total_rows, calls_skipped)

    async def _ensure_client(self):
        if self._client is None:
            self._client = httpx.AsyncClient(follow_redirects=True)
        return self._client

    async def _post(self, payload: dict, timeout: float):
        client = await self._ensure_client()
        async with asyncio.timeout(timeout):
            return await client.post(self.config.url, content=json.dumps(payload, ensure_ascii=False).encode(),
                                     headers={"Content-Type": "application/json"}, timeout=None)

    @staticmethod
    def _answer(response: httpx.Response) -> tuple[dict | None, str | None]:
        if response.status_code != 200:
            return None, f"http_{response.status_code}"
        try:
            answer = response.json()
        except ValueError:
            return None, "json"
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            return None, "busy" if isinstance(answer, dict) and answer.get("error") == "busy" else "script"
        return answer, None

    async def poll(self) -> tuple[bool, str | None]:
        """Poll only in full mode because the deployed app consumes the request."""
        if self.config.mode != "1":
            return False, None
        try:
            response = await self._post({"poll": True}, 30)
            answer, error = self._answer(response)
        except (httpx.TimeoutException, httpx.TransportError, OSError) as exc:
            return False, type(exc).__name__
        except Exception as exc:
            return False, type(exc).__name__
        if error:
            return False, error
        asked = answer.get("asked")
        return isinstance(asked, (int, float)) and asked > 0, None

    async def send(self, tabs: list[dict], now: datetime) -> tuple[bool, str | None, int | None]:
        validate_app_tabs(tabs)
        payload = {"updated": now.strftime("%Y-%m-%d %H:%M:%S"), "tabs": tabs}
        for attempt in range(2):
            try:
                response = await self._post(payload, 150)
                _, error = self._answer(response)
            except (httpx.TimeoutException, httpx.TransportError, OSError) as exc:
                error, status = type(exc).__name__, None
            else:
                status = response.status_code
            transient = status in TRANSIENT_STATUS if status is not None else error not in ("json", "script")
            if not error:
                return True, None, status
            if attempt == 0 and transient:
                await self._sleep(2)
                continue
            return False, error, status
        return False, "unknown", None

    async def sync_once(self, reason: str) -> bool:
        started = clock.monotonic()
        loop = asyncio.get_running_loop()
        try:
            snapshot = await loop.run_in_executor(self._executor, self._snapshot_builder,
                                                  self._now(), reason in ("start", "asked"))
            if not snapshot.tabs:
                self._start_pending = False
                return True
            ok, kind, status = await self.send(snapshot.tabs, self._now())
            if not ok:
                self._failure_streak += 1
                log.warning("sheet_sync result=failed kind=%s status=%s streak=%s",
                            kind, status or 0, self._failure_streak)
                return False
            await loop.run_in_executor(self._executor, save_state, self.config.state_path, snapshot.state)
            self._failure_streak = 0
            self._pending_asked = False
            self._start_pending = False
            if snapshot.calls_skipped_name:
                log.warning("sheet_calls_skipped reason=name")
            size = sum(len(json.dumps(item, ensure_ascii=False).encode()) for item in snapshot.tabs)
            log.info("sheet_sync result=ok reason=%s tabs=%s rows=%s bytes=%s seconds=%.3f",
                     reason, len(snapshot.tabs), snapshot.rows, size, clock.monotonic() - started)
            return True
        except StateError as exc:
            reason_text = str(exc)
            if reason_text.startswith("missing_rows:"):
                now_mono = clock.monotonic()
                if not self._last_missing_log or now_mono - self._last_missing_log >= 3600:
                    log.warning("sheet_blocked reason=missing_rows count=%s", reason_text.rsplit(":", 1)[1])
                    self._last_missing_log = now_mono
            else:
                log.warning("sheet_off reason=%s", reason_text)
            return False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._failure_streak += 1
            log.warning("sheet_sync result=failed kind=%s status=0 streak=%s",
                        type(exc).__name__, self._failure_streak)
            return False

    async def run(self) -> None:
        if not self.enabled:
            if self.config.reason:
                log.warning("sheet_off reason=%s", self.config.reason)
            return
        anchor = clock.monotonic()
        await self._sleep(60)
        next_sync = anchor + 60
        next_poll = anchor + 60
        first = True
        while True:
            now_mono = clock.monotonic()
            asked_now = False
            if self.config.mode == "1" and now_mono >= next_poll:
                asked, error = await self.poll()
                if error:
                    self._poll_streak += 1
                    next_poll = now_mono + poll_failure_delay(self._poll_streak)
                else:
                    self._poll_streak = 0
                    next_poll = now_mono + 60
                    asked_now = asked
                    self._pending_asked = self._pending_asked or asked
            if first or asked_now or now_mono >= next_sync:
                reason = "start" if self._start_pending else "asked" if self._pending_asked else "timer"
                success = await self.sync_once(reason)
                first = False
                if success:
                    next_sync = anchor + 300 * (int((clock.monotonic() - anchor) // 300) + 1)
                else:
                    next_sync = clock.monotonic() + failure_delay(self._failure_streak)
            wake = min(next_sync, next_poll) if self.config.mode == "1" else next_sync
            await self._sleep(max(0.05, wake - clock.monotonic()))

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        connection = self._connection
        if connection is not None:
            try:
                connection.cancel()
            except Exception:
                pass
        if self._client is not None and self._owns_client:
            await self._client.aclose()
        self._executor.shutdown(wait=False, cancel_futures=True)


def dry_run_lines(period: Period, tabs: list[dict]) -> list[str]:
    lines = [f"period={period.label} start={period.start.isoformat()} end={period.end.isoformat()}"]
    for item in tabs:
        size = len(json.dumps(item, ensure_ascii=False, sort_keys=True).encode())
        ids = message_ids(item)
        suffix = f" min_message_id={min(ids)} max_message_id={max(ids)}" if ids else ""
        lines.append(f"tab={item['name']} rows={len(item['rows'])} bytes={size}{suffix}")
    return lines


def dry_run(database_url: str, config: SheetConfig, now: datetime) -> list[str]:
    if config.reason or not config.friend_ids or config.since is None:
        raise StateError(config.reason or "scope")
    output = []
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=5,
                         options="-c statement_timeout=5000") as connection:
        connection.read_only = True
        found = connection.execute("SELECT id FROM marong.friends WHERE id = ANY(%s)",
                                   (list(config.friend_ids),)).fetchall()
        if sorted(row["id"] for row in found) != list(config.friend_ids):
            raise StateError("friends")
        for period in periods_since(config.since, now):
            tabs, _ = report_tabs.build(connection, period.start, min(period.end, now), now.tzinfo,
                                         now=now, vectors=False, friend_ids=set(config.friend_ids),
                                         include_friends=False)
            output.extend(dry_run_lines(period, rename_tabs(tabs, period)))
    return output


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="마롱이 앱 시트 동기화 점검")
    parser.add_argument("--dry-run", action="store_true", help="DB를 읽어 개수만 표시하고 웹 요청은 보내지 않음")
    args = parser.parse_args(argv)
    if not args.dry_run:
        parser.error("--dry-run만 지원합니다")
    load_dotenv()
    config = SheetConfig.from_dry_run_env()
    try:
        lines = dry_run(os.getenv("DATABASE_URL") or "postgresql:///marong", config,
                        datetime.now(ZoneInfo(os.getenv("TIMEZONE") or "Asia/Seoul")))
    except StateError as exc:
        print(f"sheet_off reason={exc}")
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
