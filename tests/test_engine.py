import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from migrationops.engine import Engine
from migrationops.planner import build_plan, load_inventory


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "state.db"
        self.engine = Engine(self.database)
        self.plan = build_plan(load_inventory("inventory.yml"), "S001")
        self.engine.initialize(self.plan)

    def test_resume_and_separate_approval_gates(self):
        self.assertEqual(self.engine.advance("S001"), "advanced")
        self.assertEqual(self.engine.advance("S001"), "advanced")
        resumed = Engine(self.database)
        resumed.initialize(self.plan)
        self.assertEqual(resumed.advance("S001"), "awaiting_approval")
        resumed.approve("S001", "demo-operator")
        resumed.approve("S001", "demo-operator")
        for _ in range(3):
            self.assertEqual(resumed.advance("S001"), "advanced")
        self.assertEqual(resumed.advance("S001"), "awaiting_approval")
        resumed.approve("S001", "demo-retirement-reviewer")
        self.assertEqual(resumed.advance("S001"), "completed")
        self.assertEqual(resumed.advance("S001"), "completed")
        report = resumed.report("S001")
        self.assertEqual(report["completed_steps"], 6)
        self.assertEqual(len(report["events"]), 9)

    def test_plan_change_rejected(self):
        changed = dict(self.plan, region="changed")
        with self.assertRaises(ValueError):
            self.engine.initialize(changed)

    def test_cannot_approve_future_stage(self):
        with self.assertRaises(ValueError):
            self.engine.approve("S001", "demo-operator")

    def test_branch_isolation(self):
        self.engine.initialize(build_plan(load_inventory("inventory.yml"), "S002"))
        self.engine.advance("S001")
        self.assertEqual(self.engine.report("S002")["completed_steps"], 0)

    def test_concurrent_advance_stops_at_gate(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda _: self.engine.advance("S001"), range(8)))
        report = self.engine.report("S001")
        self.assertEqual(report["completed_steps"], 2)
        self.assertEqual(report["status"], "awaiting_approval")
        self.assertEqual(len(report["events"]), 3)
