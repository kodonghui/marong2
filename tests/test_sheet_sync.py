"""TC-791~795: sheet period, state, change, and safety rules."""

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from marong.sheet_sync import (GUIDE_TAB, StateError, changed_tabs, ended_period_due, load_state,
                               message_ids, missing_message_ids, period_for, periods_since, rename_tabs,
                               save_state, sheet_tab_name, validate_app_tabs)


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
        self.assertFalse(ended_period_due({"checked_day": "2027-01-01"}, ended, at("2027-01-02T03:59:59")))
        self.assertTrue(ended_period_due({"checked_day": "2027-01-01"}, ended, at("2027-01-02T04:00:00")))


if __name__ == "__main__":
    unittest.main()
