"""Rollover experiment, second design (audit/DECISIONS.md D-019): written before the implementation.

The first run (16-11) saw 4 instruments out of 19 because the worker started it during the history backfill, selected
hours at |t| >= 2 among many tests, and published a Sharpe without its uncertainty. Fixed here:
- the selection threshold is Bonferroni-corrected for the number of instrument-hours tested;
- the result carries the standard error and the 95 % interval of the Sharpe and the number of days;
- the automatic run waits until every expected instrument has six months of rows;
- a later run on days never seen (after the first complete run) is scheduled once enough new days exist.
"""

import unittest
from datetime import UTC, datetime
from pathlib import Path

from _support import workspace_tempdir
from astra import rollover
from astra.evidence import EvidenceRegistry
from test_lot3_rollover import synthetic_days

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def clone(rows, symbol):
    return [{**r, "symbol": symbol} for r in rows]


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.temp = workspace_tempdir()
        self.reg = EvidenceRegistry(Path(self.temp.name) / "astra.sqlite3")
        self.reg.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def test_v1_the_selection_threshold_is_corrected_for_the_number_of_tests(self):
        self.assertAlmostEqual(rollover.bonferroni_z(1), 1.96, places=2)
        self.assertTrue(3.3 < rollover.bonferroni_z(76) < 3.5)  # 19 instruments x 4 window hours: z = 3.40
        rows = synthetic_days(60, drift_at={21: 3.0, 22: 3.0})
        report = rollover.run_experiment(self.reg, rows, NOW, label="test")
        sheet = self.reg.hypothesis(report["hypothesis_id"])["sheet"]
        self.assertAlmostEqual(sheet["parameters"]["t_min"], rollover.bonferroni_z(4), places=6)  # 1 instrument x 4

    def test_v2_the_sharpe_is_published_with_its_uncertainty(self):
        report = rollover.run_experiment(self.reg, synthetic_days(60, drift_at={21: 3.0, 22: 3.0}), NOW, label="test")
        u = report["uncertainty"]
        self.assertGreater(u["sharpe_se"], 0)
        self.assertLess(u["sharpe_ci95"][0], report["metrics"]["net_sharpe"])
        self.assertGreater(u["sharpe_ci95"][1], report["metrics"]["net_sharpe"])
        self.assertEqual(u["days"], report["metrics"]["days"])
        self.assertIn("conclusive", u)  # True only when the whole interval is above zero

    def test_v3_the_automatic_run_waits_for_every_expected_instrument(self):
        eur = synthetic_days(135)
        partial = eur + clone(synthetic_days(20), "GBPUSD")  # GBPUSD still being backfilled
        self.assertIsNone(rollover.maybe_reevaluate(self.reg, partial, NOW, expected=("EURUSD", "GBPUSD")))
        self.assertIsNone(rollover.maybe_reevaluate(self.reg, eur, NOW, expected=("EURUSD", "GBPUSD")))  # one missing
        complete = eur + clone(eur, "GBPUSD")
        first = rollover.maybe_reevaluate(self.reg, complete, NOW, expected=("EURUSD", "GBPUSD"))
        self.assertIsNotNone(first)
        self.assertEqual(sorted(self.reg.hypothesis(first["hypothesis_id"])["sheet"]["universe"]), ["EURUSD", "GBPUSD"])
        self.assertIsNone(rollover.maybe_reevaluate(self.reg, complete, NOW, expected=("EURUSD", "GBPUSD")))  # once

    def test_v4_a_run_on_days_never_seen_is_scheduled_after_the_complete_run(self):
        base = synthetic_days(135)
        first = rollover.maybe_reevaluate(self.reg, base, NOW, expected=("EURUSD",))
        end = first["sealed_period"][1]
        longer = synthetic_days(135 + rollover.OUT_OF_SAMPLE_DAYS - 5)
        self.assertIsNone(rollover.maybe_reevaluate(self.reg, longer, NOW, expected=("EURUSD",)))  # not enough new days
        enough = synthetic_days(135 + rollover.OUT_OF_SAMPLE_DAYS + 5)
        second = rollover.maybe_reevaluate(self.reg, enough, NOW, expected=("EURUSD",))
        self.assertIsNotNone(second)
        self.assertEqual(second["sealed_period"][0], end)   # sealed = only the days after the first run's data
        self.assertEqual(second["study_period"][1], end)    # study = everything the first run had
        self.assertIsNone(rollover.maybe_reevaluate(self.reg, enough, NOW, expected=("EURUSD",)))

    def test_v6_the_sheet_states_what_was_already_seen_and_the_report_says_what_was_found(self):
        base = synthetic_days(135)
        first = rollover.maybe_reevaluate(self.reg, base, NOW, expected=("EURUSD",))
        self.assertEqual(first["finding"], "AUCUNE_HEURE_RETENUE")  # no hour passed the selection: nothing was traded
        self.assertFalse(first["conclusive"])
        self.assertEqual(self.reg.hypothesis(first["hypothesis_id"])["sheet"]["prior_exposure"], "aucune")
        enough = synthetic_days(135 + rollover.OUT_OF_SAMPLE_DAYS + 5)
        second = rollover.maybe_reevaluate(self.reg, enough, NOW, expected=("EURUSD",))
        exposure = self.reg.hypothesis(second["hypothesis_id"])["sheet"]["prior_exposure"]
        self.assertIn(f"fiche n° {first['hypothesis_id']}", exposure)  # the earlier look is written in the sheet
        strong = rollover.run_experiment(self.reg, synthetic_days(60, drift_at={21: 3.0, 22: 3.0}), NOW, label="fort")
        self.assertEqual(strong["finding"], "HEURES_RETENUES_GAGNANTES")

    def test_v5_a_run_of_the_second_design_replays_identically(self):
        rows = synthetic_days(60, drift_at={21: 3.0, 22: 3.0})
        report = rollover.run_experiment(self.reg, rows, NOW, label="test")
        self.assertTrue(rollover.replay(self.reg, rows, report["final_run_id"])["identical"])
        last_day = rows[-1]["hour"][:10]  # every hour of the last sealed day, so the traded hours are among them
        changed = [{**r, "last_bid": r["last_bid"] - 0.001, "last_ask": r["last_ask"] - 0.001}
                   if r["hour"].startswith(last_day) else dict(r) for r in rows]
        self.assertFalse(rollover.replay(self.reg, changed, report["final_run_id"])["identical"])


if __name__ == "__main__":
    unittest.main()
