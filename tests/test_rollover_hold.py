"""The rollover experiment is held until its design passes an independent verification (audit/lot3/VERIFICATION.md).

Written before the change: neither the worker nor the command line may open a sealed period meanwhile.
"""

import unittest
from pathlib import Path

from _support import workspace_tempdir
from astra import cli, jobs
from astra.evidence import EvidenceRegistry


class HoldTests(unittest.TestCase):
    def test_h1_the_worker_does_not_start_the_rollover_experiment(self):
        self.assertFalse(jobs.ROLLOVER_AUTO)
        with workspace_tempdir() as temp:
            db = Path(temp) / "astra.sqlite3"
            worker = jobs.Worker(db, Path(temp) / "imports", ecb_enabled=False, massive_enabled=False)
            worker.initialize()
            self.assertIsNone(worker.maybe_reevaluate_rollover())
            registry = EvidenceRegistry(db)
            registry.initialize()
            self.assertEqual(registry.all(), [])

    def test_h2_the_command_line_does_not_open_a_sealed_period_either(self):
        self.assertEqual(cli.main(["rollover"]), 2)


if __name__ == "__main__":
    unittest.main()
