"""Transactional, offline migration simulator. No external side effects."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .planner import build_plan, load_inventory


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


class Engine:
    def __init__(self, database):
        self.database = database
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    branch TEXT PRIMARY KEY, digest TEXT NOT NULL,
                    plan TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, branch TEXT NOT NULL REFERENCES runs(branch),
                    step INTEGER NOT NULL, action TEXT NOT NULL,
                    detail TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    branch TEXT NOT NULL REFERENCES runs(branch), step INTEGER NOT NULL,
                    actor TEXT NOT NULL, PRIMARY KEY(branch, step)
                );
            """)

    def connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def initialize(self, plan):
        branch = plan["branch"]
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute("SELECT digest FROM runs WHERE branch=?", (branch,)).fetchone()
            if run:
                if run["digest"] != plan_digest(plan):
                    raise ValueError("Plan changed; use a new state database")
                return
            db.execute("INSERT INTO runs(branch,digest,plan) VALUES (?,?,?)",
                       (branch, plan_digest(plan), json.dumps(plan, sort_keys=True)))
            self.record(db, branch, 0, "preflight_passed", "Synthetic inventory validated")

    @staticmethod
    def record(db, branch, step, action, detail):
        db.execute("INSERT INTO events(branch,step,action,detail) VALUES (?,?,?,?)",
                   (branch, step, action, detail))

    @staticmethod
    def get_run(db, branch):
        row = db.execute("SELECT * FROM runs WHERE branch=?", (branch,)).fetchone()
        if row is None:
            raise ValueError("Initialize this branch first")
        return row

    def approve(self, branch, actor):
        actor = actor.strip()
        if not actor or len(actor) > 100:
            raise ValueError("Actor must contain 1-100 characters")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = self.get_run(db, branch)
            plan = json.loads(run["plan"])
            step = run["completed"] + 1
            if step > len(plan["steps"]) or not plan["steps"][step - 1]["manual_approval"]:
                raise ValueError("Next stage does not require approval")
            inserted = db.execute(
                "INSERT OR IGNORE INTO approvals(branch,step,actor) VALUES (?,?,?)",
                (branch, step, actor),
            ).rowcount
            if inserted:
                self.record(db, branch, step, "approved", actor)

    def advance(self, branch):
        """Commit exactly one simulated stage, or stop at an approval gate."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = self.get_run(db, branch)
            steps = json.loads(run["plan"])["steps"]
            step = run["completed"] + 1
            if step > len(steps):
                return "completed"
            item = steps[step - 1]
            if item["manual_approval"] and not db.execute(
                "SELECT 1 FROM approvals WHERE branch=? AND step=?", (branch, step)
            ).fetchone():
                return "awaiting_approval"
            self.record(db, branch, step, "stage_completed",
                        json.dumps({"stage": item["stage"], "host": item["host"], "simulated": True}))
            db.execute("UPDATE runs SET completed=? WHERE branch=?", (step, branch))
            return "completed" if step == len(steps) else "advanced"

    def report(self, branch):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            run = self.get_run(db, branch)
            steps = json.loads(run["plan"])["steps"]
            completed = run["completed"]
            next_step = steps[completed] if completed < len(steps) else None
            approved = next_step and db.execute(
                "SELECT 1 FROM approvals WHERE branch=? AND step=?", (branch, next_step["step"])
            ).fetchone()
            status = ("completed" if next_step is None else
                      "awaiting_approval" if next_step["manual_approval"] and not approved else "ready")
            return {
                "mode": "simulation_only", "branch": branch, "status": status,
                "completed_steps": completed, "next_step": next_step,
                "events": [dict(row) for row in db.execute(
                    "SELECT step,action,detail,created_at FROM events WHERE branch=? ORDER BY id",
                    (branch,))],
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--inventory", default="inventory.yml")
    parser.add_argument("--branch", required=True)
    parser.add_argument("--actor")
    parser.add_argument("action", choices=("init", "advance", "approve", "report"))
    args = parser.parse_args()
    try:
        plan = build_plan(load_inventory(args.inventory), args.branch)
        engine = Engine(args.database)
        if args.action == "init":
            engine.initialize(plan)
        elif args.action == "approve":
            engine.initialize(plan)
            engine.approve(args.branch, args.actor or "")
        elif args.action == "advance":
            engine.initialize(plan)
            engine.advance(args.branch)
        else:
            engine.initialize(plan)
        print(json.dumps(engine.report(args.branch), indent=2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
