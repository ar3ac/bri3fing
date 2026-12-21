"""Tests for the Clockenstein source and for the choice between calendar sources."""

import datetime
import json
import os
import pathlib
import subprocess
import sys
import time
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DESKLET_DIR = REPO_ROOT / "desklet" / "bri3fing@ar3ac"
sys.path.insert(0, str(DESKLET_DIR))

import eds_helper  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

TIMEZONES = ["UTC", "Europe/Rome", "America/New_York", "Asia/Kathmandu", "Pacific/Chatham", "Pacific/Kiritimati"]


def midnight(days):
    day = datetime.date.today() + datetime.timedelta(days=days)
    return int(datetime.datetime.combine(day, datetime.time.min).timestamp())


def raw(start, end, all_day=False, summary="Event", color="#ff0000"):
    return ("google:me:cal:id", color, summary, all_day, start, end, 0)


def query(*events, **kwargs):
    with mock.patch.object(eds_helper, "_call_clockenstein", return_value=list(events)):
        return eds_helper.get_clockenstein_events(**kwargs)["events"]


class TestClockensteinEvents(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("TZ", None)
        time.tzset()

    def test_all_day_events_across_timezones(self):
        for tz in TIMEZONES:
            with self.subTest(tz=tz):
                os.environ["TZ"] = tz
                time.tzset()
                single, multi = query(
                    raw(midnight(1), midnight(2), True, "a"), raw(midnight(1), midnight(4), True, "b"))
                tomorrow = datetime.date.today() + datetime.timedelta(days=1)
                self.assertEqual(single["end_date_str"], tomorrow.isoformat())
                self.assertEqual(single["day_category"], "tomorrow")
                self.assertEqual(single["start_time_str"], "")
                self.assertFalse(single["multi_day"])
                self.assertTrue(multi["multi_day"])
                self.assertEqual(multi["end_date_str"], (tomorrow + datetime.timedelta(days=2)).isoformat())

    def test_timed_event_ending_at_midnight_is_single_day(self):
        ev, = query(raw(midnight(2) - 3600, midnight(2)))
        self.assertFalse(ev["multi_day"])
        self.assertEqual((ev["start_time_str"], ev["end_time_str"]), ("23:00", "00:00"))

    def test_running_multi_day_event_is_listed_today(self):
        ev, = query(raw(midnight(-2), midnight(3), True))
        self.assertEqual(ev["day_category"], "today")
        self.assertTrue(ev["is_ongoing"])
        self.assertEqual(ev["date_str"], datetime.date.today().isoformat())
        self.assertNotEqual(ev["start_date_str"], ev["date_str"])

    def test_past_events_and_status_flags(self):
        now = int(time.time())
        events = [raw(now - 30, now - 10, summary="past"), raw(now + 600, now + 1200, summary="soon"),
                  raw(now - 5, now + 600, summary="now")]
        shown = {e["summary"]: e for e in query(*events)}
        self.assertEqual(set(shown), {"soon", "now"})
        self.assertTrue(shown["soon"]["is_imminent"])
        self.assertTrue(shown["now"]["is_ongoing"])
        # Events that ended yesterday stay hidden even when past events are shown
        self.assertEqual(query(raw(midnight(0) - 7200, midnight(0)), include_past_today=True), [])

    def test_untrusted_values_are_sanitized(self):
        ev, = query(raw(midnight(1), midnight(1) + 60, summary="", color="red; background: url(x)"))
        self.assertEqual(ev["calendar_color"], "#4285F4")
        self.assertEqual(ev["summary"], "(Untitled event)")
        self.assertFalse(ev["calendar_writable"])


class TestSourceSelection(unittest.TestCase):
    def pick(self, source, online, clockenstein=True):
        failure = None if clockenstein else eds_helper.BackendUnavailable("missing")
        with mock.patch.object(eds_helper, "has_eds_online_calendars", return_value=online), \
                mock.patch.object(eds_helper, "get_events", return_value="evolution"), \
                mock.patch.object(eds_helper, "get_clockenstein_events", return_value="clockenstein",
                                  side_effect=failure):
            return eds_helper.get_briefing(source)

    def test_automatic_choice(self):
        self.assertEqual(self.pick("auto", online=True), "evolution")
        self.assertEqual(self.pick("auto", online=False), "clockenstein")
        self.assertEqual(self.pick("auto", online=False, clockenstein=False), "evolution")

    def test_explicit_choice(self):
        self.assertEqual(self.pick("evolution", online=False), "evolution")
        self.assertEqual(self.pick("clockenstein", online=True), "clockenstein")
        with self.assertRaises(eds_helper.BackendUnavailable):
            self.pick("clockenstein", online=True, clockenstein=False)

    def test_eds_libraries_without_service(self):
        error = GLib.Error.new_literal(Gio.dbus_error_quark(), "unknown", Gio.DBusError.SERVICE_UNKNOWN)
        with mock.patch.object(eds_helper, "EDataServer") as eds:
            eds.SourceRegistry.new_sync.side_effect = error
            self.assertFalse(eds_helper.has_eds_online_calendars())
            with self.assertRaisesRegex(eds_helper.BackendUnavailable, "sudo apt install evolution-data-server"):
                eds_helper.get_source_registry()

    def test_no_backend_reports_json_error(self):
        env = dict(os.environ, DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent")
        proc = subprocess.run([sys.executable, str(DESKLET_DIR / "eds_helper.py"), "events"],
                              capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "error")


if __name__ == "__main__":
    unittest.main()
