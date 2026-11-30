"""Tick store fixes (audit/DECISIONS.md D-019): written before the implementation.

- a UTC day is sealed only once the stream of that instrument has passed the end of the day (the 29-11 day was sealed
  while the bridge was still catching up after an outage), or seven days after its end;
- the daily break of the metals (23:00 to 01:00 in the server clock) is a session pause, not an unexplained gap;
- a day sealed too early gets a complement file with the late ticks; the original file is never rewritten and the
  hourly summaries of that day are rebuilt from all the ticks.
"""

import gzip
import unittest
from pathlib import Path

from _support import workspace_tempdir
from astra.ticks import TickStore
from test_ticks import every_minute, ms, payload


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.temp = workspace_tempdir()
        self.dir = Path(self.temp.name)
        self.store = TickStore(self.dir / "ticks.sqlite3", self.dir / "archive")
        self.store.initialize()

    def tearDown(self):
        self.temp.cleanup()


class SealTimingTests(StoreCase):
    def test_l1_a_day_waits_until_the_stream_has_passed_its_end(self):
        late = ms("2026-11-19 06:00")  # catching up after an outage: day 18 arrives the next morning
        first = every_minute("2026-11-18 10:00", 700)
        self.assertEqual(self.store.record(payload("EURUSD", first), late)["sealed"], 0)
        rest = every_minute("2026-11-18 21:40", 141)  # ends at 00:00 on the 19th: the stream passes the end of the 18th
        self.assertEqual(self.store.record(payload("EURUSD", rest), late + 1000)["sealed"], 1)
        seal = self.store.verify_seals()[0]
        self.assertEqual(seal["day"], "2026-11-18")
        self.assertEqual(seal["rows"], len(self.store.ticks("EURUSD", "2026-11-18")))

    def test_l2_a_day_without_any_later_tick_is_sealed_seven_days_after_its_end(self):
        self.store.record(payload("EURUSD", every_minute("2026-11-18 10:00", 10)), ms("2026-11-18 11:00"))
        self.assertEqual(self.store.record(payload("GBPUSD", every_minute("2026-11-24 10:00", 1)),
                                           ms("2026-11-24 10:01"))["sealed"], 0)
        self.assertEqual(self.store.record(payload("GBPUSD", every_minute("2026-11-26 10:00", 1)),
                                           ms("2026-11-26 10:01"))["sealed"], 2)  # EURUSD 18 (7 days) and GBPUSD 24

    def test_l5_a_day_sealed_too_early_gets_a_complement_and_its_hours_are_rebuilt(self):
        self.store.record(payload("EURUSD", every_minute("2026-11-18 10:00", 30)), ms("2026-11-18 11:00"))
        early = self.store.seal("EURUSD", "2026-11-18", "MetaQuotes-Demo", "test")  # forced, as on 29-11
        original = Path(early["path"]).read_bytes()
        self.store.record(payload("EURUSD", every_minute("2026-11-18 10:30", 30)), ms("2026-11-18 11:05"))
        added = self.store.complement("EURUSD", "2026-11-18", "MetaQuotes-Demo")
        self.assertEqual(added["rows"], 30)
        self.assertEqual(Path(early["path"]).read_bytes(), original)  # the original file is never rewritten
        self.assertEqual(len(gzip.decompress(Path(added["path"]).read_bytes()).splitlines()), 31)  # header + 30
        self.assertEqual(self.store.sealed_symbols("2026-11-18"), ["EURUSD"])  # one query, no file read
        self.assertEqual([c["day"] for c in self.store.verify_seals(day="2026-11-18")], ["2026-11-18"])
        check = next(c for c in self.store.verify_seals() if c["day"] == "2026-11-18")
        self.assertTrue(check["file_ok"])
        self.assertTrue(check["database_ok"])  # original + complement = the ticks in the database
        hours = [h for h in self.store.hours("EURUSD") if h["hour"].startswith("2026-11-18T10")]
        self.assertEqual(hours[0]["ticks"], 60)  # rebuilt from every tick of the hour
        self.assertEqual(self.store.complement("EURUSD", "2026-11-18", "MetaQuotes-Demo")["rows"], 0)  # idempotent


class PurgedDayTests(StoreCase):
    FAR = "2027-03-01 00:00"  # long after the 14-day retention

    def test_l6_gaps_and_costs_read_the_sealed_files_once_the_database_is_purged(self):
        rows = every_minute("2026-11-18 00:00", 24 * 60, spread_pips=0.4)
        for start in range(0, len(rows), 700):
            self.store.record(payload("EURUSD", rows[start:start + 700]), ms("2026-11-18 23:59"))
        self.store.seal("EURUSD", "2026-11-18", "MetaQuotes-Demo", "test")
        self.store.purge(ms(self.FAR), force=True)
        self.assertEqual(self.store.ticks("EURUSD", "2026-11-18"), [])  # gone from the database
        self.assertEqual(self.store.gaps("EURUSD", "2026-11-18"), [])  # no false hole: the sealed file is read
        self.assertEqual(self.store.costs("EURUSD", ["2026-11-18"])["by_hour_utc"][10]["samples"], 60)

    def test_l7_a_complement_never_destroys_hours_of_a_partly_purged_day(self):
        self.store.record(payload("EURUSD", every_minute("2026-11-18 10:00", 30)), ms("2026-11-18 11:00"))
        self.store.seal("EURUSD", "2026-11-18", "MetaQuotes-Demo", "test")
        self.store.record(payload("EURUSD", every_minute("2026-11-18 10:30", 30)), ms("2026-11-18 11:05"))
        with self.store._connect() as db:  # the early ticks have left the database, the late ones are still there
            db.execute("DELETE FROM ticks WHERE symbol = 'EURUSD' AND t < ?", (ms("2026-11-18 10:30"),))
        added = self.store.complement("EURUSD", "2026-11-18", "MetaQuotes-Demo")
        self.assertEqual(added["rows"], 30)
        hours = [h for h in self.store.hours("EURUSD") if h["hour"].startswith("2026-11-18T10")]
        self.assertEqual(hours[0]["ticks"], 60)  # rebuilt from the files and the database together
        self.store.purge(ms(self.FAR), force=True)
        self.assertEqual(self.store.complement("EURUSD", "2026-11-18", "MetaQuotes-Demo")["rows"], 0)
        self.assertEqual(len([h for h in self.store.hours("EURUSD") if h["hour"].startswith("2026-11-18")]), 1)


class MetalSessionTests(StoreCase):
    def _day(self, symbol, day, skip):
        rows = every_minute(f"{day} 00:00", 24 * 60, skip=skip)
        for start in range(0, len(rows), 700):
            self.store.record(payload(symbol, rows[start:start + 700]), ms(f"{day} 23:59"))

    def test_l3_the_metals_daily_break_is_a_session_pause(self):
        winter_break = set(range(21 * 60, 23 * 60))  # 21:00 to 23:00 UTC = 23:00 to 01:00 server time in winter
        self._day("XAUUSD", "2026-11-18", winter_break)
        self.assertEqual([g["label"] for g in self.store.gaps("XAUUSD", "2026-11-18")], ["pause_quotidienne"])
        self._day("EURUSD", "2026-11-18", winter_break)  # the same silence on a currency pair is a real gap
        self.assertEqual([g["label"] for g in self.store.gaps("EURUSD", "2026-11-18")], ["inexplique"])

    def test_l4_the_friday_close_of_the_metals_is_the_week_end(self):
        self._day("XAGUSD", "2026-11-20", set(range(21 * 60, 24 * 60)))  # Friday: last tick 20:59 UTC
        self.assertEqual({g["label"] for g in self.store.gaps("XAGUSD", "2026-11-20")}, {"week-end"})


if __name__ == "__main__":
    unittest.main()
