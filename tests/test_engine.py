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

    def test_failed_stage_blocks_and_retry_resumes(self):
        self.engine.advance("S001")
        self.assertEqual(self.engine.advance("S001", inject_failure=True), "failed")
        resumed = Engine(self.database)
        self.assertEqual(resumed.advance("S001"), "failed")
        self.assertEqual(resumed.report("S001")["completed_steps"], 1)
        resumed.retry("S001")
        self.assertEqual(resumed.advance("S001"), "advanced")
        self.assertEqual(resumed.report("S001")["completed_steps"], 2)

    def test_failure_revokes_stage_approval(self):
        for _ in range(2):
            self.engine.advance("S001")
        self.engine.approve("S001", "demo-reviewer")
        self.assertEqual(self.engine.advance("S001", inject_failure=True), "failed")
        with self.assertRaises(ValueError):
            self.engine.approve("S001", "demo-reviewer")
        self.engine.retry("S001")
        self.assertEqual(self.engine.advance("S001"), "awaiting_approval")

    def test_rollback_compensates_in_reverse_and_requires_restart(self):
        for _ in range(2):
            self.engine.advance("S001")
        self.engine.approve("S001", "demo-reviewer")
        self.engine.advance("S001")
        self.engine.advance("S001", inject_failure=True)
        self.engine.rollback("S001")
        self.engine.rollback("S001")
        report = self.engine.report("S001")
        self.assertEqual(report["status"], "rolled_back")
        self.assertEqual(report["completed_steps"], 0)
        self.assertEqual([e["step"] for e in report["events"] if e["action"] == "stage_compensated"], [3, 2, 1])
        self.assertEqual(self.engine.advance("S001"), "rolled_back")
        self.engine.restart("S001")
        for _ in range(2):
            self.engine.advance("S001")
        self.assertEqual(self.engine.advance("S001"), "awaiting_approval")

    def test_retirement_cannot_be_rolled_back(self):
        for _ in range(2):
            self.engine.advance("S001")
        self.engine.approve("S001", "demo-reviewer")
        for _ in range(3):
            self.engine.advance("S001")
        self.engine.approve("S001", "demo-retirement-reviewer")
        self.engine.advance("S001")
        with self.assertRaises(ValueError):
            self.engine.rollback("S001")
        self.assertEqual(self.engine.report("S001")["status"], "completed")

    def test_read_only_report_does_not_create_database(self):
        missing = Path(self.directory.name) / "missing.db"
        from sqlite3 import OperationalError
        with self.assertRaises(OperationalError):
            Engine(missing, readonly=True).report("S001")
        self.assertFalse(missing.exists())
        reader = Engine(self.database, readonly=True)
        self.assertEqual(reader.report("S001")["completed_steps"], 0)
        self.assertFalse(reader.changed)

    def test_host_address_changes_plan_digest(self):
        branches = load_inventory("inventory.yml")
        branches["S001"]["hosts"]["target"]["address"] = "192.0.2.200"
        with self.assertRaises(ValueError):
            self.engine.initialize(build_plan(branches, "S001"))
