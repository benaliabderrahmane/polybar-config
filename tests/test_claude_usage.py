#!/usr/bin/env python3
"""Tests for scripts/claude-usage.py -- run with `python3 -m unittest discover tests`.

Stdlib only, on purpose: this has to be runnable on a fresh machine right after
cloning, before anything is installed.

Nothing here touches the network or the real cache file: `fetch` is replaced per
test and CACHE is redirected into a temp dir.
"""

import datetime
import importlib.util
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

MODULE_PATH = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "claude-usage.py"

_spec = importlib.util.spec_from_file_location("claude_usage", MODULE_PATH)
cu = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cu)

UTC = datetime.timezone.utc


def iso_in(seconds):
    """An ISO 8601 stamp `seconds` from now, shaped like the endpoint's."""
    moment = datetime.datetime.now(UTC) + datetime.timedelta(seconds=seconds)
    return moment.isoformat()


class Countdown(unittest.TestCase):
    def test_hours_pad_minutes_to_keep_the_width_stable(self):
        self.assertEqual(cu.countdown(2 * 3600 + 14 * 60), "2h14m")
        self.assertEqual(cu.countdown(2 * 3600 + 4 * 60), "2h04m")
        self.assertEqual(cu.countdown(3600), "1h00m")

    def test_under_an_hour_drops_the_hours(self):
        self.assertEqual(cu.countdown(47 * 60), "47m")
        self.assertEqual(cu.countdown(60), "1m")
        self.assertEqual(cu.countdown(3599), "59m")

    def test_sub_minute_does_not_render_as_zero(self):
        self.assertEqual(cu.countdown(59), "<1m")
        self.assertEqual(cu.countdown(1), "<1m")

    def test_passed_or_unknown_renders_nothing(self):
        self.assertEqual(cu.countdown(0), "")
        self.assertEqual(cu.countdown(-120), "")
        self.assertEqual(cu.countdown(None), "")

    def test_truncates_rather_than_rounds_up(self):
        # 1h59m59s must not read as 2h00m -- the window would still be open.
        self.assertEqual(cu.countdown(2 * 3600 - 1), "1h59m")


class SecondsUntil(unittest.TestCase):
    def test_future_is_positive_and_past_is_negative(self):
        self.assertGreater(cu.seconds_until(iso_in(600)), 0)
        self.assertLess(cu.seconds_until(iso_in(-600)), 0)

    def test_offset_form_from_the_endpoint_parses(self):
        self.assertAlmostEqual(
            cu.seconds_until("2026-08-03T17:30:00.701146+00:00")
            - (
                datetime.datetime(2026, 8, 3, 17, 30, 0, 701146, tzinfo=UTC)
                - datetime.datetime.now(UTC)
            ).total_seconds(),
            0,
            delta=5,
        )

    def test_naive_stamp_is_read_as_utc_not_local(self):
        naive = (datetime.datetime.now(UTC) + datetime.timedelta(hours=1)).replace(
            tzinfo=None
        )
        self.assertAlmostEqual(cu.seconds_until(naive.isoformat()), 3600, delta=5)

    def test_missing_or_malformed_is_unknown_rather_than_an_error(self):
        self.assertIsNone(cu.seconds_until(None))
        self.assertIsNone(cu.seconds_until(""))
        self.assertIsNone(cu.seconds_until("not a timestamp"))
        self.assertIsNone(cu.seconds_until(1754239800))


class ParseWindows(unittest.TestCase):
    def test_limits_array_is_preferred_and_carries_resets_at(self):
        stamp = iso_in(3600)
        values = cu.windows(
            {
                "five_hour": {"utilization": 99.0, "resets_at": iso_in(1)},
                "limits": [
                    {"kind": "session", "percent": 7, "severity": "normal",
                     "resets_at": stamp},
                    {"kind": "weekly_all", "percent": 64, "severity": "normal",
                     "resets_at": iso_in(86400)},
                ],
            }
        )
        self.assertEqual(values["session"]["pct"], 7)
        self.assertEqual(values["session"]["resets_at"], stamp)
        self.assertEqual(values["week"]["pct"], 64)

    def test_falls_back_to_window_objects_when_limits_is_absent(self):
        stamp = iso_in(3600)
        values = cu.windows(
            {
                "five_hour": {"utilization": 33.0, "resets_at": stamp},
                "seven_day": {"utilization": 31.0, "resets_at": iso_in(86400)},
            }
        )
        # utilization is already a percentage on the wire -- 33.0 means 33%.
        self.assertEqual(values["session"]["pct"], 33)
        self.assertEqual(values["session"]["resets_at"], stamp)
        self.assertEqual(values["week"]["pct"], 31)

    def test_null_resets_at_is_kept_as_unknown(self):
        values = cu.windows(
            {"limits": [{"kind": "session", "percent": 0, "resets_at": None}]}
        )
        self.assertIsNone(values["session"]["resets_at"])

    def test_absent_windows_are_skipped_not_zeroed(self):
        self.assertEqual(cu.windows({"limits": []}), {})
        self.assertEqual(cu.windows({"five_hour": None, "seven_day": None}), {})

    def test_cached_values_survive_a_json_round_trip(self):
        values = cu.windows(
            {"limits": [{"kind": "session", "percent": 7, "resets_at": iso_in(60)}]}
        )
        self.assertEqual(json.loads(json.dumps(values)), values)


class AnyResetPassed(unittest.TestCase):
    def test_true_once_a_window_has_rolled_over(self):
        self.assertTrue(cu.any_reset_passed({"session": {"resets_at": iso_in(-1)}}))

    def test_false_while_every_window_is_still_open(self):
        self.assertFalse(cu.any_reset_passed({"session": {"resets_at": iso_in(60)}}))

    def test_unknown_reset_does_not_count_as_passed(self):
        self.assertFalse(cu.any_reset_passed({"session": {"resets_at": None}}))
        self.assertFalse(cu.any_reset_passed({}))


class Render(unittest.TestCase):
    def session(self, pct=7, severity="normal", seconds=2 * 3600 + 14 * 60 + 5):
        return {
            "session": {"pct": pct, "severity": severity, "resets_at": iso_in(seconds)},
            "week": {"pct": 64, "severity": "normal", "resets_at": iso_in(86400)},
        }

    def test_countdown_follows_the_session_percentage(self):
        self.assertIn("7%%{F#707880}(2h14m)", cu.render(self.session()))

    def test_only_the_session_window_gets_a_countdown(self):
        # One "(" in the output means the week's day-scale reset stayed out.
        self.assertEqual(cu.render(self.session()).count("("), 1)

    def test_percent_is_doubled_for_polybar_when_coloured(self):
        # polybar reads a bare % as the start of a token, so a literal one is %%.
        self.assertIn("95%%", cu.render(self.session(pct=95)))

    def test_thresholds_colour_the_percentage(self):
        self.assertIn(cu.ALERT, cu.render(self.session(pct=91)))
        self.assertIn(cu.WARN, cu.render(self.session(pct=75)))
        plain = cu.render(self.session(pct=10))
        self.assertNotIn(cu.ALERT, plain)
        self.assertNotIn(cu.WARN, plain)

    def test_server_severity_escalates_a_low_number(self):
        self.assertIn(cu.WARN, cu.render(self.session(pct=3, severity="warning")))
        self.assertIn(cu.ALERT, cu.render(self.session(pct=3, severity="critical")))

    def test_passed_reset_drops_the_countdown_but_keeps_the_number(self):
        out = cu.render(self.session(seconds=-30))
        self.assertNotIn("(", out)
        self.assertIn("7%", out)

    def test_unknown_reset_drops_the_countdown(self):
        values = self.session()
        values["session"]["resets_at"] = None
        self.assertNotIn("(", cu.render(values))

    def test_stale_values_are_marked(self):
        self.assertIn("~", cu.render(self.session(), stale=True))
        self.assertNotIn("~", cu.render(self.session()))

    def test_no_values_is_a_dim_placeholder(self):
        self.assertEqual(cu.render({}), "%{F#707880}CL --%{F-}")


class MainCaching(unittest.TestCase):
    """The fetch/render split: the bar polls every minute, the API every 5."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cache = pathlib.Path(self.tmp.name) / "usage.json"
        self.addCleanup(mock.patch.object(cu, "CACHE", cache).stop)
        mock.patch.object(cu, "CACHE", cache).start()
        self.cache = cache
        self.addCleanup(mock.patch.object(cu, "access_token", lambda: "t").stop)
        mock.patch.object(cu, "access_token", lambda: "t").start()

    # A few seconds of slack past the round two hours: the countdown truncates,
    # so an exactly-7200s stamp renders as 1h59m by the time render() reads it.
    def payload(self, session_pct=7, session_in=2 * 3600 + 5):
        return {
            "limits": [
                {"kind": "session", "percent": session_pct, "severity": "normal",
                 "resets_at": iso_in(session_in)},
                {"kind": "weekly_all", "percent": 64, "severity": "normal",
                 "resets_at": iso_in(86400)},
            ]
        }

    def run_main(self, fetch):
        """Run main() with `fetch` stubbed; return its printed line."""
        with mock.patch.object(cu, "fetch", fetch), mock.patch(
            "builtins.print"
        ) as printed:
            cu.main()
        self.assertEqual(printed.call_count, 1)
        return printed.call_args[0][0]

    def test_first_run_fetches_and_caches(self):
        calls = []

        def fetch(token):
            calls.append(token)
            return self.payload()

        out = self.run_main(fetch)
        self.assertEqual(len(calls), 1)
        self.assertIn("7%", out)
        self.assertIn("(2h00m)", out)
        self.assertEqual(json.loads(self.cache.read_text())["version"], cu.CACHE_VERSION)

    def test_second_run_inside_the_ttl_does_not_call_the_api(self):
        self.run_main(lambda token: self.payload())

        def explode(token):
            raise AssertionError("fetched inside the TTL")

        out = self.run_main(explode)
        self.assertIn("7%", out)
        self.assertNotIn("~", out)  # cached-but-young is not stale

    def test_countdown_ticks_down_between_api_calls(self):
        """The point of the split: a cached render still counts down."""
        self.run_main(lambda token: self.payload(session_in=2 * 3600 + 14 * 60 + 5))
        first = self.run_main(lambda token: self.payload())  # served from cache
        self.assertIn("(2h14m)", first)

        # Rewind the cache's clock by 15 minutes without touching its values;
        # the countdown must have moved even though the numbers have not.
        blob = json.loads(self.cache.read_text())
        blob["windows"]["session"]["resets_at"] = iso_in(2 * 3600 - 60 + 5)
        self.cache.write_text(json.dumps(blob))
        later = self.run_main(lambda token: self.payload())
        self.assertIn("(1h59m)", later)

    def test_expired_ttl_fetches_again(self):
        self.run_main(lambda token: self.payload(session_pct=7))
        blob = json.loads(self.cache.read_text())
        blob["fetched_at"] -= cu.CACHE_TTL + 1
        blob["attempted_at"] -= cu.CACHE_TTL + 1
        self.cache.write_text(json.dumps(blob))

        out = self.run_main(lambda token: self.payload(session_pct=42))
        self.assertIn("42%", out)

    def test_a_passed_reset_forces_a_fetch_before_the_ttl(self):
        self.run_main(lambda token: self.payload(session_pct=99, session_in=1))
        blob = json.loads(self.cache.read_text())
        blob["windows"]["session"]["resets_at"] = iso_in(-1)
        # Let the attempt gate through; the TTL itself has not expired.
        blob["attempted_at"] -= cu.CACHE_TTL + 1
        self.cache.write_text(json.dumps(blob))

        out = self.run_main(lambda token: self.payload(session_pct=0))
        self.assertIn("0%", out)

    def test_a_failed_fetch_shows_the_cache_marked_stale(self):
        self.run_main(lambda token: self.payload(session_pct=7))
        blob = json.loads(self.cache.read_text())
        blob["fetched_at"] -= cu.CACHE_TTL + 1
        blob["attempted_at"] -= cu.CACHE_TTL + 1
        self.cache.write_text(json.dumps(blob))

        def offline(token):
            raise OSError("network is unreachable")

        out = self.run_main(offline)
        self.assertIn("~", out)
        self.assertIn("7%", out)

    def test_an_outage_is_retried_once_per_ttl_not_once_per_poll(self):
        """A 60-second bar must not become one API call a minute when offline."""
        calls = []

        def offline(token):
            calls.append(token)
            raise OSError("network is unreachable")

        for _ in range(5):
            self.run_main(offline)
        self.assertEqual(len(calls), 1)

    def test_the_fetch_slot_is_claimed_before_the_request_not_after(self):
        """One instance runs per bar off a shared cache; a late claim lets them
        all pass the gate and fire concurrent requests."""
        seen = {}

        def fetch(token):
            # Whatever a sibling instance would read if it started right now.
            seen["blob"] = json.loads(self.cache.read_text())
            return self.payload()

        self.run_main(fetch)

        blob = seen.get("blob")
        self.assertIsNotNone(blob, "cache was not written before the request")
        # Present *and* recent enough to gate a sibling -- that is the condition
        # main() tests before deciding to fetch.
        self.assertLess(
            cu.moment(blob.get("attempted_at")) + cu.CACHE_TTL - time.time(),
            cu.CACHE_TTL + 1,
        )
        self.assertGreater(cu.moment(blob.get("attempted_at")), time.time() - 5)

    def test_a_failed_request_still_leaves_the_slot_claimed(self):
        """The claim must survive the failure, or an outage becomes a retry storm
        across every bar at once."""
        def offline(token):
            raise OSError("network is unreachable")

        self.run_main(offline)
        blob = json.loads(self.cache.read_text())
        self.assertGreater(cu.moment(blob.get("attempted_at")), time.time() - 5)

    def test_no_cache_and_no_network_is_the_placeholder(self):
        def offline(token):
            raise OSError("network is unreachable")

        self.assertEqual(self.run_main(offline), cu.render({}))

    def test_a_version_1_cache_is_discarded_rather_than_misread(self):
        self.cache.write_text(json.dumps({"session": [7, "normal"]}))
        out = self.run_main(lambda token: self.payload(session_pct=42))
        self.assertIn("42%", out)
        self.assertNotIn("~", out)

    def test_corrupt_cache_does_not_crash_the_bar(self):
        self.cache.write_text("{ this is not json")
        out = self.run_main(lambda token: self.payload(session_pct=42))
        self.assertIn("42%", out)

    def test_a_missing_token_degrades_instead_of_tracebacking(self):
        with mock.patch.object(cu, "access_token", side_effect=LookupError("no token")):
            out = self.run_main(lambda token: self.payload())
        self.assertEqual(out, cu.render({}))


class AccessToken(unittest.TestCase):
    def test_claude_token_wins_over_mcp_server_tokens(self):
        # An MCP plugin login adds its own accessToken under mcpOAuth; sending
        # that one to the usage endpoint gets a 401 and the bar reads `CL --`.
        with tempfile.TemporaryDirectory() as tmp:
            creds = pathlib.Path(tmp) / ".credentials.json"
            creds.write_text(json.dumps({
                "claudeAiOauth": {"accessToken": "claude"},
                "organizationUuid": "org",
                "mcpOAuth": {"plugin:x": {"accessToken": "mcp"}},
            }))
            with mock.patch.object(cu, "CREDENTIALS", creds):
                self.assertEqual(cu.access_token(), "claude")


if __name__ == "__main__":
    unittest.main()
