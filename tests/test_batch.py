import tempfile
import unittest
from pathlib import Path

from migrationops.batch import run_batch
from migrationops.engine import Engine
from migrationops.planner import load_inventory


class BatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "batch.db"
        self.inventory = load_inventory("inventory.yml")

    def test_parallel_branches_stop_at_approval(self):
        result = run_batch(self.database, self.inventory, list(self.inventory), workers=4)
        self.assertEqual(result["counts"], {"awaiting_approval": 4})
        self.assertTrue(all(row["completed_steps"] == 2 for row in result["branches"]))

    def test_failure_isolated_and_resume(self):
        codes = ["S001", "S002"]
        result = run_batch(self.database, self.inventory, codes, failures={"S001": 2})
        self.assertEqual(result["counts"], {"awaiting_approval": 1, "failed": 1})
        engine = Engine(self.database)
        engine.retry("S001")
        engine.approve("S002", "demo-reviewer")
        result = run_batch(self.database, self.inventory, codes)
        self.assertEqual([row["completed_steps"] for row in result["branches"]], [2, 5])
        self.assertEqual(result["counts"], {"awaiting_approval": 2})
        engine.approve("S002", "demo-retirement-reviewer")
        result = run_batch(self.database, self.inventory, codes)
        self.assertEqual(result["counts"], {"awaiting_approval": 1, "completed": 1})

    def test_invalid_selection_never_creates_database(self):
        for codes, workers in [([], 2), (["S001", "S001"], 2), (["all"], 2), (["S001"], 0)]:
            with self.assertRaises(ValueError):
                run_batch(self.database, self.inventory, codes, workers)
            self.assertFalse(self.database.exists())

    def test_plan_drift_isolated(self):
        run_batch(self.database, self.inventory, ["S001"])
        self.inventory["S001"]["hosts"]["target"]["address"] = "192.0.2.200"
        result = run_batch(self.database, self.inventory, ["S001", "S002"])
        self.assertEqual(result["counts"], {"awaiting_approval": 1, "error": 1})
