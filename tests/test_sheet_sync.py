"""TC-791~795: sheet period, state, change, and safety rules."""

import asyncio
from datetime import datetime
import gc
import logging
from pathlib import Path
import psycopg
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from aiohttp import web

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from marong.sheet_sync import (GUIDE_TAB, SheetConfig, SheetSync, Snapshot, StateError, changed_tabs,
                               dry_run, dry_run_lines, ended_period_due, failure_delay, load_state, message_ids, missing_message_ids,
                               period_for, periods_since, poll_failure_delay, rename_tabs, save_state,
                               scoped_message_ids, sheet_tab_name, validate_app_tabs)
import marong.sheet_sync as sheet_sync_module
from marong.work_loops import LOCKS, run_locked
from pg import TestDB


TZ = ZoneInfo("Asia/Seoul")


def at(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=TZ)


def tab(name, rows):
    return {"name": name, "headers": ["번호", "내용"], "rows": rows, "widths": [8, 20], "wrap": []}


class SheetSyncStateTest(unittest.TestCase):
    def test_tc791_period_boundaries_and_names(self):
        periods = periods_since(at("2026-12-26T15:40:08"), at("2027-12-31T23:59:59"))
        self.assertEqual(periods[0].label, "2026-12-26~")
        self.assertEqual(periods[1].label, "2027-01")
        self.assertEqual(periods[-1].label, "2027-12")
        self.assertEqual(period_for(periods, at("2026-12-26T15:40:08")), periods[0])
        self.assertEqual(period_for(periods, at("2027-01-01T00:00:00")), periods[1])
        self.assertEqual(sheet_tab_name("대화", periods[0]), "앱 대화 2026-12-26~")
        self.assertEqual(sheet_tab_name("대화", periods[1]), "앱 대화 2027-01")
        with self.assertRaises(ValueError):
            period_for(periods, at("2026-12-26T15:40:07"))

    def test_tc792_only_app_tabs_can_be_sent(self):
        period = periods_since(at("2026-12-26T15:40:08"), at("2026-12-27T00:00:00"))[0]
        source = [tab("읽는 법", [["안내"]]), tab("대화", [[1, "=글"]]), tab("임베딩", []),
                  tab("친구·공유", [["제외"]])]
        renamed = rename_tabs(source, period)
        self.assertEqual([item["name"] for item in renamed], [GUIDE_TAB, "앱 대화 2026-12-26~"])
        validate_app_tabs(renamed)
        with self.assertRaises(ValueError):
            validate_app_tabs([tab("대화", [])])

    def test_tc793_atomic_state_survives_interrupted_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state" / "sheet-sync.json"
            state, first = load_state(path, [7], {"앱 대화 2026-12-26~": "2026-12-26T15:40:08+09:00"})
            self.assertTrue(first)
            state["periods"]["p"] = {"message_ids": [1, 2], "hashes": {"a": "b"}}
            save_state(path, state)
            before = path.read_bytes()
            interrupted = path.with_name(path.name + ".interrupted")
            interrupted.write_text("{", encoding="utf-8")
            loaded, first = load_state(path, [7], state["tab_periods"])
            self.assertFalse(first)
            self.assertEqual(loaded["periods"]["p"]["message_ids"], [1, 2])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_tc794_missing_rows_scope_and_corrupt_state(self):
        self.assertEqual(missing_message_ids([1, 2, 3], [1, 3]), [2])
        self.assertEqual(missing_message_ids([1, 2], [1, 2]), [])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sheet-sync.json"
            save_state(path, {"version": 1, "friend_ids": [7], "tab_periods": {"앱 대화": "a"}, "periods": {}})
            with self.assertRaisesRegex(StateError, "scope"):
                load_state(path, [8], {"앱 대화": "a"})
            path.write_text("not-json", encoding="utf-8")
            with self.assertRaisesRegex(StateError, "state"):
                load_state(path, [7], {"앱 대화": "a"})

    def test_tc795_changed_force_and_ended_daily_check(self):
        guide = tab(GUIDE_TAB, [["안내"]])
        talk = tab("앱 대화 2027-01", [[2, "둘"], [1, "하나"]])
        selected, hashes = changed_tabs([guide, talk], {})
        self.assertEqual([item["name"] for item in selected], [GUIDE_TAB, talk["name"]])
        selected, _ = changed_tabs([guide, talk], hashes)
        self.assertEqual([item["name"] for item in selected], [GUIDE_TAB])
        selected, _ = changed_tabs([guide, talk], hashes, force=[talk["name"]])
        self.assertEqual([item["name"] for item in selected], [GUIDE_TAB, talk["name"]])
        self.assertEqual(message_ids(talk), [1, 2])

        ended = periods_since(at("2026-12-26T15:40:08"), at("2027-01-02T00:00:00"))[0]
        self.assertTrue(ended_period_due({}, ended, at("2027-01-01T00:01:00")))
        self.assertFalse(ended_period_due({"ended_checked_day": "2027-01-01"}, ended, at("2027-01-02T03:59:59")))
        self.assertTrue(ended_period_due({"ended_checked_day": "2027-01-01"}, ended, at("2027-01-02T04:00:00")))

    def test_tc797_dry_run_contains_counts_and_ids_only(self):
        period = periods_since(at("2026-12-26T15:40:08"), at("2026-12-27T00:00:00"))[0]
        tabs = [tab(GUIDE_TAB, [["SECRET-CONTENT"]]),
                tab("앱 대화 2026-12-26~", [[8, "SECRET-CONTENT"], [5, "PERSON-NAME"]])]
        output = "\n".join(dry_run_lines(period, tabs))
        self.assertIn("rows=2", output)
        self.assertIn("min_message_id=5 max_message_id=8", output)
        self.assertNotIn("SECRET-CONTENT", output)
        self.assertNotIn("PERSON-NAME", output)


class FakeSheetApp:
    def __init__(self):
        self.tabs = {name: b"unchanged-" + name.encode() for name in
                     ("읽는 법", "대화", "새로고침", "임베딩", "들어간 기억", "요약·메모", "친구·공유", "통화 세션")}
        self.posts = []
        self.asked = 0
        self.fail_uploads = 0
        self.delay = 0
        self.runner = None

    async def start(self):
        app = web.Application()
        app.router.add_post("/exec", self.post)
        app.router.add_get("/result", self.result)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}/exec"

    async def close(self):
        await self.runner.cleanup()

    async def post(self, request):
        payload = await request.json()
        self.posts.append(payload)
        return web.Response(status=302, headers={"Location": "/result"})

    async def result(self, request):
        if self.delay:
            await asyncio.sleep(self.delay)
        payload = self.posts[-1]
        if payload.get("poll"):
            asked, self.asked = self.asked, 0
            return web.json_response({"ok": True, "asked": asked})
        for index, item in enumerate(payload["tabs"]):
            self.tabs[item["name"]] = json_bytes(item)
            if self.fail_uploads and index == 0:
                self.fail_uploads -= 1
                return web.Response(status=500)
        return web.json_response({"ok": True, "tabs": len(payload["tabs"])})


def json_bytes(value):
    import json
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode()


class SheetSyncNetworkTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = FakeSheetApp()
        self.url = await self.server.start()
        self.temp = tempfile.TemporaryDirectory()

    async def asyncTearDown(self):
        await self.server.close()
        self.temp.cleanup()

    def config(self, mode="1"):
        return SheetConfig(mode, self.url, (7,), at("2026-12-26T15:40:08"),
                           Path(self.temp.name) / "sheet-sync.json")

    def snapshot(self, text="=지어낸 말"):
        state = {"version": 1, "friend_ids": [7], "tab_periods": {}, "periods": {}}
        tabs = [tab(GUIDE_TAB, [["안내"]]), tab("앱 대화 2026-12-26~", [[1, text]])]
        return Snapshot(tabs, state, 2)

    async def test_tc796_asked_is_held_until_upload_succeeds_and_guide_does_not_poll(self):
        self.server.asked = 123
        sync = SheetSync("unused", self.config(), snapshot_builder=lambda now, force: self.snapshot())
        asked, error = await sync.poll()
        self.assertTrue(asked)
        self.assertIsNone(error)
        sync._pending_asked = True
        self.server.fail_uploads = 2
        self.assertFalse(await sync.sync_once("asked"))
        self.assertTrue(sync._pending_asked)
        self.assertTrue(await sync.sync_once("asked"))
        self.assertFalse(sync._pending_asked)
        await sync.close()

        before = len(self.server.posts)
        guide = SheetSync("unused", self.config("guide"), snapshot_builder=lambda now, force: self.snapshot())
        self.assertEqual(await guide.poll(), (False, None))
        self.assertEqual(len(self.server.posts), before)
        await guide.close()

    async def test_tc796_failed_asked_refresh_obeys_backoff(self):
        class FakeClock:
            value = 0.0

            def monotonic(self):
                return self.value

            async def sleep(self, seconds):
                self.value += seconds
                if self.value >= 24 * 60:
                    raise asyncio.CancelledError

        fake = FakeClock()
        sync = SheetSync("unused", self.config(), sleep=fake.sleep,
                         snapshot_builder=lambda now, force: self.snapshot())
        polls = 0
        attempts = []

        async def poll():
            nonlocal polls
            polls += 1
            return polls == 1, None

        async def fail(reason):
            attempts.append((fake.value, reason))
            sync._failure_streak += 1
            return False

        sync.poll = poll
        sync.sync_once = fail
        with patch.object(sheet_sync_module.clock, "monotonic", fake.monotonic):
            with self.assertRaises(asyncio.CancelledError):
                await sync.run()
        self.assertEqual(attempts, [(60, "start"), (360, "start"), (960, "start")])
        self.assertTrue(sync._pending_asked)
        await sync.close()

    async def test_tc797_backoff_and_logs_do_not_expose_payload_or_url(self):
        self.assertEqual([failure_delay(i) for i in range(1, 6)], [300, 600, 1200, 1800, 1800])
        self.assertEqual([poll_failure_delay(i) for i in range(1, 6)], [60, 120, 240, 300, 300])
        sync = SheetSync("unused", self.config(), snapshot_builder=lambda now, force: self.snapshot("SECRET-CONTENT"))
        self.server.fail_uploads = 2
        with self.assertLogs("marong.sheet_sync", logging.WARNING) as captured:
            self.assertFalse(await sync.sync_once("timer"))
        output = "\n".join(captured.output)
        self.assertNotIn("SECRET-CONTENT", output)
        self.assertNotIn(self.url, output)
        await sync.close()

    async def test_tc798_slow_work_does_not_block_loop_and_cancel_is_fast(self):
        def slow_builder(now, force):
            time.sleep(0.2)
            return self.snapshot()

        sync = SheetSync("unused", self.config(), snapshot_builder=slow_builder)
        started = time.monotonic()
        task = asyncio.create_task(sync.sync_once("timer"))
        await asyncio.sleep(0.02)
        self.assertLess(time.monotonic() - started, 0.1)
        self.assertTrue(await task)
        self.server.delay = 10
        send = asyncio.create_task(sync.send(self.snapshot().tabs, at("2026-12-27T00:00:00")))
        await asyncio.sleep(0.02)
        send.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await send
        closed = time.monotonic()
        await sync.close()
        self.assertLess(time.monotonic() - closed, 3)

    async def test_tc801_redirect_retry_preserves_old_tabs_and_formula_text(self):
        old = dict(self.server.tabs)
        self.server.fail_uploads = 1
        sync = SheetSync("unused", self.config(), snapshot_builder=lambda now, force: self.snapshot())
        self.assertTrue(await sync.sync_once("start"))
        self.assertEqual({name: self.server.tabs[name] for name in old}, old)
        written = self.server.tabs["앱 대화 2026-12-26~"].decode()
        self.assertIn("=지어낸 말", written)
        self.assertEqual(len([post for post in self.server.posts if "tabs" in post]), 2)
        await sync.close()

    async def test_tc793_real_database_retry_and_next_snapshot(self):
        database = TestDB()
        database.apply_unified_prerequisites()
        database.apply_unified()
        friend = database.admin("INSERT INTO marong.friends(name) VALUES ('시험 친구') RETURNING id")[0][0]
        database.admin("INSERT INTO marong.people(user_key,name,friend_id) VALUES ('app-user:retry','시험 친구',%s)",
                       (friend,))
        database.admin("INSERT INTO marong.rooms(room_key,is_channel,owner_friend_id) "
                       "VALUES ('app:retry',true,%s)", (friend,))
        first = database.admin(
            "INSERT INTO marong.messages(room_key,user_key,role,content,created_at) "
            "VALUES ('app:retry','app-user:retry','user','지어낸 첫 글',%s) RETURNING id",
            (at("2026-12-28T12:00:00"),),
        )[0][0]
        config = SheetConfig("1", self.url, (friend,), at("2026-12-26T15:40:08"),
                             Path(self.temp.name) / "real-db-state.json")
        sync = SheetSync(database.app_url, config, now=lambda: at("2026-12-29T00:05:00"))
        try:
            self.server.fail_uploads = 1
            self.assertTrue(await sync.sync_once("start"))
            state, _ = load_state(config.state_path, (friend,), {})
            period = next(iter(state["periods"].values()))
            self.assertIn(first, period["message_ids"])
            second = database.admin(
                "INSERT INTO marong.messages(room_key,user_key,role,content,created_at) "
                "VALUES ('app:retry','app-user:retry','user','지어낸 다음 글',%s) RETURNING id",
                (at("2026-12-28T12:01:00"),),
            )[0][0]
            self.assertTrue(await sync.sync_once("timer"))
            state, _ = load_state(config.state_path, (friend,), {})
            period = next(iter(state["periods"].values()))
            self.assertEqual(period["message_ids"], [first, second])
        finally:
            await sync.close()
            database.close()

    async def test_tc793_restart_failure_resends_every_tab_until_first_success(self):
        database = TestDB()
        database.apply_unified_prerequisites()
        database.apply_unified()
        friend = database.admin("INSERT INTO marong.friends(name) VALUES ('시험 친구') RETURNING id")[0][0]
        database.admin("INSERT INTO marong.people(user_key,name,friend_id) VALUES ('app-user:restart','시험 친구',%s)",
                       (friend,))
        database.admin("INSERT INTO marong.rooms(room_key,is_channel,owner_friend_id) "
                       "VALUES ('app:restart',true,%s)", (friend,))
        database.admin("INSERT INTO marong.messages(room_key,user_key,role,content,created_at) "
                       "VALUES ('app:restart','app-user:restart','user','지어낸 글',%s)",
                       (at("2026-12-28T12:00:00"),))
        config = SheetConfig("1", self.url, (friend,), at("2026-12-26T15:40:08"),
                             Path(self.temp.name) / "restart-state.json")
        seed = SheetSync(database.app_url, config, now=lambda: at("2026-12-29T00:05:00"))
        save_state(config.state_path, seed._build_snapshot(at("2026-12-29T00:05:00"), False).state)
        await seed.close()
        sync = SheetSync(database.app_url, config, now=lambda: at("2026-12-29T00:06:00"))
        try:
            self.server.fail_uploads = 2
            self.assertFalse(await sync.sync_once("start"))
            self.assertTrue(sync._start_pending)
            self.assertTrue(await sync.sync_once("start" if sync._start_pending else "timer"))
            sent = [item["name"] for item in self.server.posts[-1]["tabs"]]
            self.assertIn("앱 대화 2026-12-26~", sent)
            self.assertFalse(sync._start_pending)
        finally:
            await sync.close()
            database.close()


class SheetSyncIntegrationTest(unittest.TestCase):
    def fixture(self, folder):
        database = TestDB()
        database.apply_unified_prerequisites()
        database.apply_unified()
        friend = database.admin("INSERT INTO marong.friends(name) VALUES ('시험 친구') RETURNING id")[0][0]
        database.admin("INSERT INTO marong.people(user_key,name,friend_id) VALUES ('app-user:test','시험 친구',%s)",
                       (friend,))
        database.admin("INSERT INTO marong.rooms(room_key,is_channel,owner_friend_id) VALUES ('app:test',true,%s)",
                       (friend,))
        config = SheetConfig("1", "http://127.0.0.1/unused", (friend,), at("2026-12-26T15:40:08"),
                             Path(folder) / "sheet-sync.json")
        return database, friend, SheetSync(database.app_url, config)

    @staticmethod
    def add_message(database, when, content="지어낸 글"):
        return database.admin(
            "INSERT INTO marong.messages(room_key,user_key,role,content,created_at) "
            "VALUES ('app:test','app-user:test','user',%s,%s) RETURNING id", (content, when),
        )[0][0]

    def test_tc795_empty_previously_sent_tab_is_cleared(self):
        with tempfile.TemporaryDirectory() as folder:
            database, friend, sync = self.fixture(folder)
            try:
                message = self.add_message(database, at("2026-12-27T00:00:00"))
                summary = database.admin(
                    "INSERT INTO marong.summaries(room_key,first_id,last_id,content,created_at) "
                    "VALUES ('app:test',%s,%s,'지어낸 요약',%s) RETURNING id",
                    (message, message, at("2026-12-27T00:01:00")),
                )[0][0]
                first = sync._build_snapshot(at("2026-12-27T00:05:00"), False)
                self.assertTrue(next(item for item in first.tabs if item["name"].startswith("앱 요약·메모"))["rows"])
                save_state(sync.config.state_path, first.state)
                forget = database.admin(
                    "INSERT INTO marong.memory_forgets(friend_id,via,request_key) "
                    "VALUES (%s,'screen','sheet-test') RETURNING id", (friend,),
                )[0][0]
                database.admin(
                    "INSERT INTO marong.forget_marks(forget_id,friend_id,target_type,target_id,state) "
                    "VALUES (%s,%s,'summary',%s,'hidden')", (forget, friend, summary),
                )
                second = sync._build_snapshot(at("2026-12-27T00:10:00"), False)
                cleared = next(item for item in second.tabs if item["name"].startswith("앱 요약·메모"))
                self.assertEqual(cleared["rows"], [])
            finally:
                asyncio.run(sync.close())
                database.close()

    def test_tc794_missing_ended_period_does_not_block_current_period(self):
        with tempfile.TemporaryDirectory() as folder:
            database, _, sync = self.fixture(folder)
            try:
                old = self.add_message(database, at("2026-12-31T23:58:00"), "지어낸 옛 글")
                self.add_message(database, at("2027-01-01T00:01:00"), "지어낸 현재 글")
                first = sync._build_snapshot(at("2027-01-02T04:01:00"), False)
                save_state(sync.config.state_path, first.state)
                database.admin("DELETE FROM marong.messages WHERE id=%s", (old,))
                current = self.add_message(database, at("2027-01-02T05:00:00"), "지어낸 새 글")
                with self.assertLogs("marong.sheet_sync", logging.WARNING) as captured:
                    second = sync._build_snapshot(at("2027-01-03T04:01:00"), False)
                names = [item["name"] for item in second.tabs]
                self.assertIn("앱 대화 2027-01", names)
                self.assertNotIn("앱 대화 2026-12-26~", names)
                self.assertIn(current, message_ids(next(item for item in second.tabs if item["name"] == "앱 대화 2027-01")))
                self.assertIn("reason=missing_rows", "\n".join(captured.output))
            finally:
                asyncio.run(sync.close())
                database.close()

    def test_tc794_missing_current_period_marks_guide_as_blocked(self):
        with tempfile.TemporaryDirectory() as folder:
            database, _, sync = self.fixture(folder)
            try:
                missing = self.add_message(database, at("2026-12-27T00:00:00"))
                first = sync._build_snapshot(at("2026-12-27T00:05:00"), False)
                save_state(sync.config.state_path, first.state)
                database.admin("DELETE FROM marong.messages WHERE id=%s", (missing,))
                blocked = sync._build_snapshot(at("2026-12-27T00:10:00"), False)
                guide = next(item for item in blocked.tabs if item["name"] == GUIDE_TAB)
                lines = [row[0] for row in guide["rows"]]
                self.assertTrue(any("갱신 막힘" in line and "1개" in line for line in lines))
                self.assertFalse(any(line.startswith("마지막 갱신:") for line in lines))
            finally:
                asyncio.run(sync.close())
                database.close()

    def test_tc795_ended_period_is_checked_after_midnight_and_not_forced_later(self):
        with tempfile.TemporaryDirectory() as folder:
            database, _, sync = self.fixture(folder)
            try:
                self.add_message(database, at("2026-12-31T23:58:00"))
                first = sync._build_snapshot(at("2026-12-31T23:59:00"), False)
                save_state(sync.config.state_path, first.state)
                late = self.add_message(database, at("2026-12-31T23:59:30"), "지어낸 늦은 글")
                self.add_message(database, at("2027-01-01T00:01:00"))
                after_midnight = sync._build_snapshot(at("2027-01-01T00:04:00"), False)
                ended = next(item for item in after_midnight.tabs if item["name"] == "앱 대화 2026-12-26~")
                self.assertIn(late, message_ids(ended))
                save_state(sync.config.state_path, after_midnight.state)
                daily = sync._build_snapshot(at("2027-01-02T04:01:00"), True)
                self.assertNotIn("앱 대화 2026-12-26~", [item["name"] for item in daily.tabs])
                self.assertIn("앱 대화 2027-01", [item["name"] for item in daily.tabs])
            finally:
                asyncio.run(sync.close())
                database.close()

    def test_tc794_deleted_or_moved_rows_block_but_forgotten_rows_do_not(self):
        database = TestDB()
        try:
            friend = database.admin("INSERT INTO marong.friends(name) VALUES ('시험 친구') RETURNING id")[0][0]
            database.admin("ALTER TABLE marong.rooms ADD COLUMN owner_friend_id bigint REFERENCES marong.friends(id)")
            database.admin(
                "INSERT INTO marong.rooms(room_key,owner_friend_id) VALUES "
                "('app:kept',%s),('app:moved',%s),('legacy:excluded',%s)",
                (friend, friend, friend),
            )
            kept, moved, excluded = [row[0] for row in database.admin(
                "INSERT INTO marong.messages(room_key,role,content) VALUES "
                "('app:kept','user','지어낸 글'),('app:moved','user','지어낸 글'),"
                "('legacy:excluded','user','지어낸 글') RETURNING id"
            )]
            with psycopg.connect(database.app_url, row_factory=psycopg.rows.dict_row) as connection:
                self.assertEqual(scoped_message_ids(connection, [kept, moved, excluded], [friend]), [kept, moved])
                # Forget markers do not remove the underlying selected-room row, so they are safe.
                self.assertEqual(missing_message_ids([kept], scoped_message_ids(connection, [kept], [friend])), [])
            database.admin("UPDATE marong.rooms SET owner_friend_id=NULL WHERE room_key='app:moved'")
            database.admin("DELETE FROM marong.messages WHERE id=%s", (kept,))
            with psycopg.connect(database.app_url, row_factory=psycopg.rows.dict_row) as connection:
                existing = scoped_message_ids(connection, [kept, moved], [friend])
            self.assertEqual(missing_message_ids([kept, moved], existing), [kept, moved])
        finally:
            database.close()

    def test_tc799_database_lock_allows_one_then_handoff(self):
        self.assertEqual(LOCKS["sheet"], 11)
        database = TestDB()

        async def scenario():
            first_started = asyncio.Event()
            release = asyncio.Event()
            second_started = asyncio.Event()

            async def first():
                first_started.set()
                await release.wait()

            async def second():
                second_started.set()

            one = asyncio.create_task(run_locked(database.app_url, "sheet", first, retry=0.02))
            await first_started.wait()
            two = asyncio.create_task(run_locked(database.app_url, "sheet", second, retry=0.02))
            await asyncio.sleep(0.08)
            self.assertFalse(second_started.is_set())
            release.set()
            await asyncio.wait_for(one, 1)
            await asyncio.wait_for(two, 1)
            self.assertTrue(second_started.is_set())

        try:
            asyncio.run(scenario())
        finally:
            database.close()

    def test_tc800_configuration_never_raises(self):
        base = {"STATE_DIRECTORY": "/tmp/state"}
        self.assertFalse(SheetConfig.from_env(base).enabled)
        for changed, reason in (({"MARONG_SHEET": "bad"}, "mode"),
                                ({"MARONG_SHEET": "1"}, "url"),
                                ({"MARONG_SHEET": "1", "SHEET_URL": "https://script.google.com/macros/s/x/exec"}, "friends"),
                                ({"MARONG_SHEET": "1", "SHEET_URL": "https://script.google.com/macros/s/x/exec",
                                  "MARONG_SHEET_FRIENDS": "x"}, "friends"),
                                ({"MARONG_SHEET": "1", "SHEET_URL": "https://script.google.com/macros/s/x/exec",
                                  "MARONG_SHEET_FRIENDS": "7", "MARONG_SHEET_SINCE": "bad"}, "since")):
            config = SheetConfig.from_env({**base, **changed})
            self.assertFalse(config.enabled)
            self.assertEqual(config.reason, reason)
        valid = SheetConfig.from_env({**base, "MARONG_SHEET": "guide",
                                      "SHEET_URL": "https://script.google.com/macros/s/x/exec",
                                      "MARONG_SHEET_FRIENDS": "7", "MARONG_SHEET_SINCE": "2026-12-26T15:40:08+09:00"})
        self.assertTrue(valid.enabled)
        utc = SheetConfig.from_env({**base, "MARONG_SHEET": "guide",
                                    "SHEET_URL": "https://script.google.com/macros/s/x/exec",
                                    "MARONG_SHEET_FRIENDS": "7", "MARONG_SHEET_SINCE": "2026-12-26T06:40:08Z"})
        self.assertEqual(utc.since, valid.since)
        self.assertEqual(periods_since(utc.since, at("2027-01-01T08:59:59")),
                         periods_since(valid.since, at("2027-01-01T08:59:59")))
        dry = SheetConfig.from_dry_run_env({**base, "MARONG_SHEET": "0", "MARONG_SHEET_FRIENDS": "7",
                                            "MARONG_SHEET_SINCE": "2026-12-26T15:40:08+09:00"})
        self.assertIsNone(dry.reason)
        self.assertEqual(dry.friend_ids, (7,))
        self.assertIsNotNone(dry.since)

    def test_tc797_dry_run_works_while_delivery_mode_is_off(self):
        with tempfile.TemporaryDirectory() as folder:
            database, friend, sync = self.fixture(folder)
            try:
                self.add_message(database, at("2026-12-28T12:00:00"))
                config = SheetConfig.from_dry_run_env({
                    "STATE_DIRECTORY": folder,
                    "MARONG_SHEET": "0",
                    "MARONG_SHEET_FRIENDS": str(friend),
                    "MARONG_SHEET_SINCE": "2026-12-26T15:40:08+09:00",
                })
                output = dry_run(database.app_url, config, at("2026-12-29T00:00:00"))
                self.assertTrue(any(line.startswith("tab=앱 대화") and "rows=1" in line for line in output))
            finally:
                asyncio.run(sync.close())
                database.close()

    def test_tc803_fifty_monthly_snapshots_do_not_keep_ten_megabytes(self):
        def rss_kib():
            for line in Path("/proc/self/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
            self.fail("VmRSS is unavailable")

        def fixture_tabs():
            return [
                tab(GUIDE_TAB, [["안내"]]),
                tab("앱 대화 2027-01", [[index, "지어낸 대화"] for index in range(1400)]),
                tab("앱 임베딩 2027-01", [[index, "0.1, 0.2"] for index in range(1400)]),
                tab("앱 들어간 기억 2027-01", [[index, "지어낸 기억"] for index in range(4195)]),
            ]

        _, hashes = changed_tabs(fixture_tabs(), {})
        gc.collect()
        before = rss_kib()
        for _ in range(50):
            selected, new_hashes = changed_tabs(fixture_tabs(), hashes)
            self.assertEqual([item["name"] for item in selected], [GUIDE_TAB])
            hashes = new_hashes
        del selected, new_hashes
        gc.collect()
        self.assertLess(rss_kib() - before, 10 * 1024)


if __name__ == "__main__":
    unittest.main()
