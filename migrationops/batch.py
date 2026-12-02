"""Bounded, offline batch orchestration. Never grants approvals automatically."""
import argparse
import json
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .engine import Engine, plan_digest
from .planner import build_plan, load_inventory


def run_batch(database, inventory, codes, workers=2, failures=None):
    failures = failures or {}
    codes = sorted(codes)
    if not codes or len(codes) != len(set(codes)):
        raise ValueError("Select unique branch codes")
    if not 1 <= workers <= 16:
        raise ValueError("Workers must be between 1 and 16")
    plans = {code: build_plan(inventory, code) for code in codes}
    if any(code not in plans or step not in range(1, 7) for code, step in failures.items()):
        raise ValueError("Invalid failure injection")
    Engine(database)

    def process(code):
        try:
            engine = Engine(database)
            plan = plans[code]
            engine.initialize(plan)
            for _ in range(len(plan["steps"])):
                report = engine.report(code, expected_digest=plan_digest(plan))
                if report["status"] != "ready":
                    break
                result = engine.advance(
                    code, inject_failure=failures.get(code) == report["next_step"]["step"]
                )
                if result != "advanced":
                    break
            report = engine.report(code, expected_digest=plan_digest(plan))
            return {"branch": code, "status": report["status"],
                    "completed_steps": report["completed_steps"], "next_step": report["next_step"]}
        except (ValueError, sqlite3.Error, OSError) as exc:
            return {"branch": code, "status": "error", "detail": str(exc)}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(process, codes))
    return {"mode": "simulation_only", "workers": workers, "total": len(codes),
            "counts": dict(sorted(Counter(row["status"] for row in results).items())),
            "branches": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--inventory", default="inventory.yml")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--branch", action="append")
    scope.add_argument("--region")
    scope.add_argument("--all", action="store_true")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--fail", action="append", default=[], metavar="BRANCH:STEP")
    args = parser.parse_args()
    try:
        inventory = load_inventory(args.inventory)
        codes = args.branch or [
            code for code, branch in inventory.items()
            if args.all or branch["region"] == args.region
        ]
        failures = {}
        for entry in args.fail:
            code, step = entry.split(":")
            if code in failures:
                raise ValueError("Duplicate failure injection")
            failures[code] = int(step)
        result = run_batch(args.database, inventory, codes, args.workers, failures)
        print(json.dumps(result, indent=2))
        if result["counts"].get("error") or result["counts"].get("failed"):
            raise SystemExit(1)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
