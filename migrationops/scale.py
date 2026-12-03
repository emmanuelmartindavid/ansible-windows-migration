"""Reproducible scale scenario using documentation-only addresses and disposable state."""
import argparse
import csv
import ipaddress
import json
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from .batch import run_batch
from .engine import Engine
from .planner import load_inventory


def synthetic_inventory(count):
    if not 1 <= count <= 999:
        raise ValueError("Synthetic branch count must be between 1 and 999")
    regions = {}
    base = int(ipaddress.IPv6Address("2001:db8::"))
    for number in range(1, count + 1):
        code = f"S{number:03d}"
        group = regions.setdefault(f"region_demo_{(number - 1) // 50 + 1:02d}", {"children": {}})
        group["children"][code] = {"hosts": {
            f"{code}_{role}": {
                "ansible_host": str(ipaddress.IPv6Address(base + number * 2 + offset)),
                "migration_role": role,
            }
            for offset, role in enumerate(("hypervisor", "target"))
        }}
    return {"all": {"children": regions}}


def exercise(count=500, workers=8):
    start = perf_counter()
    with tempfile.TemporaryDirectory(prefix="migrationops-scale-") as directory:
        path = Path(directory)
        inventory_path = path / "inventory.json"
        inventory_path.write_text(json.dumps(synthetic_inventory(count)), encoding="utf-8")
        inventory = load_inventory(inventory_path)
        codes = sorted(inventory)
        database = path / "state.db"
        failed = codes[::50]
        rolled_back = set(failed[::2])
        first = run_batch(database, inventory, codes, workers, {code: 2 for code in failed})
        expected = {"awaiting_approval": count - len(failed), "failed": len(failed)}
        if first["counts"] != {key: value for key, value in expected.items() if value}:
            raise RuntimeError("Unexpected first-wave results")
        engine = Engine(database)
        for code in failed:
            if code in rolled_back:
                engine.rollback(code)
            else:
                engine.retry(code)
        second = run_batch(database, inventory, codes, workers)
        active = [code for code in codes if code not in rolled_back]
        if any(row["status"] != "awaiting_approval" for row in second["branches"] if row["branch"] in active):
            raise RuntimeError("Expected cutover approval gate")
        # These approvals are explicit scenario fixtures, not real authorizations.
        for code in active:
            engine.approve(code, "synthetic-cutover-reviewer")
        third = run_batch(database, inventory, codes, workers)
        if any(row["completed_steps"] != 5 or row["status"] != "awaiting_approval"
               for row in third["branches"] if row["branch"] in active):
            raise RuntimeError("Expected retirement approval gate")
        for code in active:
            engine.approve(code, "synthetic-retirement-reviewer")
        final = run_batch(database, inventory, codes, workers)
        expected_final = {"completed": len(active), "rolled_back": len(rolled_back)}
        if final["counts"] != {key: value for key, value in expected_final.items() if value}:
            raise RuntimeError("Unexpected final-wave results")
        rows = []
        for code in codes:
            report = engine.report(code)
            actions = Counter(event["action"] for event in report["events"])
            if report["status"] == "completed" and actions["stage_completed"] != 6:
                raise RuntimeError("Duplicate or missing stage")
            if code in rolled_back and actions["stage_compensated"] != 1:
                raise RuntimeError("Missing compensation")
            rows.append({"branch": code, "status": report["status"],
                         "completed_steps": report["completed_steps"],
                         "failures": actions["stage_failed"],
                         "retries": actions["retry_requested"],
                         "compensations": actions["stage_compensated"]})
        return {
            "mode": "simulation_only", "branches": count, "synthetic_hosts": count * 2,
            "workers": workers, "injected_failures": len(failed),
            "final_counts": final["counts"], "elapsed_seconds": round(perf_counter() - start, 3),
            "results": rows,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branches", type=int, default=500)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = exercise(args.branches, args.workers)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "scale-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (args.output / "scale-report.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(report["results"][0]))
        writer.writeheader()
        writer.writerows(report["results"])
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))


if __name__ == "__main__":
    main()
