import json
import tempfile
import unittest
from pathlib import Path

from migrationops.planner import load_inventory
from migrationops.scale import exercise, synthetic_inventory


class ScaleTests(unittest.TestCase):
    def test_large_inventory_has_unique_documentation_hosts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.json"
            path.write_text(json.dumps(synthetic_inventory(500)), encoding="utf-8")
            branches = load_inventory(path)
        self.assertEqual(len(branches), 500)
        addresses = {host["address"] for branch in branches.values() for host in branch["hosts"].values()}
        self.assertEqual(len(addresses), 1000)
        self.assertTrue(all(address.startswith("2001:db8:") for address in addresses))

    def test_small_scale_exercise(self):
        report = exercise(51, 4)
        self.assertEqual(report["final_counts"], {"completed": 50, "rolled_back": 1})
        self.assertEqual(report["injected_failures"], 2)
        self.assertEqual(sum(row["retries"] for row in report["results"]), 1)
        self.assertEqual(sum(row["compensations"] for row in report["results"]), 1)

    def test_inventory_bounds(self):
        for count in (0, 1000):
            with self.assertRaises(ValueError):
                synthetic_inventory(count)
