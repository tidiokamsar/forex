"""Server switch by configuration (mandate 5.4, BESOINS B-001). Written before the implementation.

A second MT5 server is allowed by configuration only (ASTRA_MT5_EXTRA_SERVERS="Name=IANA/Zone"); the account still has
to report DEMO; the server clock is checked against the configured zone at connection; the ticks of each server live
in their own store, never mixed; a DEMO paper account can be moved to the candles of the new server.
"""

import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from _support import workspace_tempdir
from astra import mt5_servers
from astra.brokers.mt5_demo import Mt5DemoError, Mt5DemoFeed
from astra.ticks import TickStore
from test_mt5_demo import FakeMt5

CTI = "citytradersimperium-real"


class ConfigTests(unittest.TestCase):
    def test_s1_an_extra_server_comes_from_configuration_only(self):
        zones = mt5_servers.parse_zones("citytradersimperium-real=Europe/Athens")
        self.assertEqual(zones, {"MetaQuotes-Demo": "Europe/Athens", CTI: "Europe/Athens"})
        self.assertEqual(mt5_servers.parse_zones(""), {"MetaQuotes-Demo": "Europe/Athens"})
        for bad in ("nozone", "x=Not/AZone", "=Europe/Athens", "a b=Europe/Athens"):
            with self.assertRaises(ValueError, msg=bad):
                mt5_servers.parse_zones(bad)
        self.assertTrue(mt5_servers.representative(CTI))
        self.assertFalse(mt5_servers.representative("MetaQuotes-Demo"))


class ClockTests(unittest.TestCase):
    def fake(self, offset_hours, live=True):
        """A terminal whose EURUSD tick is ``offset_hours`` ahead of UTC; ``live``: its time advances at each read."""

        fake = FakeMt5(server="MetaQuotes-Demo")
        state = {"raw": int(datetime.now(UTC).timestamp() + offset_hours * 3600)}

        def tick(symbol):
            if live:
                state["raw"] += 1
            return SimpleNamespace(bid=1.1, ask=1.1001, time=state["raw"], time_msc=state["raw"] * 1000)

        fake.symbol_info_tick = tick
        return fake

    def test_s5_an_old_tick_that_looks_like_another_zone_is_not_a_clock_error(self):
        expected = ZoneInfo("Europe/Athens").utcoffset(datetime.now(UTC).replace(tzinfo=None)).total_seconds() / 3600
        # market closed for an hour: the last tick is 60 minutes old and does not move; no refusal, no check
        with Mt5DemoFeed(module=self.fake(expected - 1, live=False), pause=lambda s: None) as feed:
            self.assertFalse(feed.account["clock_checked"])

    def test_s2_a_server_clock_that_does_not_match_the_configured_zone_is_refused(self):
        expected = ZoneInfo("Europe/Athens").utcoffset(datetime.now(UTC).replace(tzinfo=None)).total_seconds() / 3600
        with Mt5DemoFeed(module=self.fake(expected), pause=lambda s: None) as feed:
            self.assertTrue(feed.account["clock_checked"])
        with self.assertRaises(Mt5DemoError):  # a live tick (its time advances) in another zone: refused
            Mt5DemoFeed(module=self.fake(expected + 1), pause=lambda s: None).connect()

    def test_s3_a_closed_market_skips_the_clock_check_without_refusing(self):
        fake = FakeMt5(server="MetaQuotes-Demo")
        fake.symbol_info_tick = lambda symbol: SimpleNamespace(bid=1.1, ask=1.1001, time=1_000_000)
        with Mt5DemoFeed(module=fake) as feed:
            self.assertFalse(feed.account["clock_checked"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = workspace_tempdir()
        self.db = Path(self.temp.name) / "astra.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_s4_each_server_has_its_own_tick_store(self):
        default = TickStore.beside(self.db)
        same = TickStore.beside(self.db, "MetaQuotes-Demo")
        other = TickStore.beside(self.db, CTI)
        self.assertEqual(default.path, same.path)
        self.assertEqual(default.path.name, "ticks.sqlite3")  # the existing MetaQuotes data keeps its file
        self.assertNotEqual(other.path, default.path)
        self.assertNotEqual(other.archive, default.archive)
        self.assertIn("citytradersimperium-real", other.path.name)


if __name__ == "__main__":
    unittest.main()
