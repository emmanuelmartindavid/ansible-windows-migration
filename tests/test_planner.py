import json
import tempfile
import unittest
from pathlib import Path

from migrationops.planner import build_plan, load_inventory


class PlannerTests(unittest.TestCase):
    def test_all_branches_are_isolated(self):
        inventory = load_inventory("inventory.yml")
        self.assertEqual(len(inventory), 4)
        for code in inventory:
            plan = build_plan(inventory, code)
            self.assertEqual(plan["mode"], "simulation_only")
            self.assertEqual(len(plan["steps"]), 6)
            self.assertTrue(all(step["host"].startswith(code + "_") for step in plan["steps"]))
            self.assertTrue(plan["steps"][-1]["manual_approval"])

    def test_rejects_patterns(self):
        with self.assertRaises(ValueError):
            build_plan(load_inventory("inventory.yml"), "all")

    def test_rejects_non_documentation_addresses(self):
        data = json.loads(Path("inventory.yml").read_text())
        host = data["all"]["children"]["region_demo_a"]["children"]["S001"]["hosts"]["S001_hypervisor"]
        host["ansible_host"] = "10.0.0.1"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.json"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_inventory(path)

    def test_rejects_duplicate_address(self):
        data = json.loads(Path("inventory.yml").read_text())
        hosts = data["all"]["children"]["region_demo_a"]["children"]["S001"]["hosts"]
        hosts["S001_target"]["ansible_host"] = hosts["S001_hypervisor"]["ansible_host"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.json"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_inventory(path)
