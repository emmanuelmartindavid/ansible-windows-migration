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
    def __init__(self, database, readonly=False):
        self.database = database
        self.readonly = readonly
        self.changed = False
        if readonly:
            return
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    branch TEXT PRIMARY KEY, digest TEXT NOT NULL,
                    plan TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS run_control (
                    branch TEXT PRIMARY KEY REFERENCES runs(branch),
                    state TEXT NOT NULL CHECK(state IN ('failed','rolled_back'))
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
        db = sqlite3.connect(
            Path(self.database).resolve().as_uri() + '?mode=ro' if self.readonly else self.database,
            timeout=10, uri=self.readonly,
        )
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

    def record(self, db, branch, step, action, detail):
        db.execute("INSERT INTO events(branch,step,action,detail) VALUES (?,?,?,?)",
                   (branch, step, action, detail))
        self.changed = True

    @staticmethod
    def get_run(db, branch):
        row = db.execute("SELECT * FROM runs WHERE branch=?", (branch,)).fetchone()
        if row is None:
            raise ValueError("Initialize this branch first")
        return row

    @staticmethod
    def control(db, branch):
        row = db.execute("SELECT state FROM run_control WHERE branch=?", (branch,)).fetchone()
        return row["state"] if row else "ready"

    def approve(self, branch, actor):
        actor = actor.strip()
        if not actor or len(actor) > 100:
            raise ValueError("Actor must contain 1-100 characters")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = self.get_run(db, branch)
            if self.control(db, branch) != "ready":
                raise ValueError("Resolve the blocked run before approval")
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

    def advance(self, branch, inject_failure=False):
        """Commit exactly one simulated stage, or stop at an approval gate."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = self.get_run(db, branch)
            state = self.control(db, branch)
            if state != "ready":
                return state
            steps = json.loads(run["plan"])["steps"]
            step = run["completed"] + 1
            if step > len(steps):
                return "completed"
            item = steps[step - 1]
            if item["manual_approval"] and not db.execute(
                "SELECT 1 FROM approvals WHERE branch=? AND step=?", (branch, step)
            ).fetchone():
                return "awaiting_approval"
            if inject_failure:
                db.execute("INSERT INTO run_control(branch,state) VALUES (?, 'failed')", (branch,))
                db.execute("DELETE FROM approvals WHERE branch=? AND step=?", (branch, step))
                self.record(db, branch, step, "stage_failed",
                            json.dumps({"stage": item["stage"], "reason": "injected failure", "simulated": True}))
                return "failed"
            self.record(db, branch, step, "stage_completed",
                        json.dumps({"stage": item["stage"], "host": item["host"], "simulated": True}))
            db.execute("UPDATE runs SET completed=? WHERE branch=?", (step, branch))
            return "completed" if step == len(steps) else "advanced"

    def retry(self, branch):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = self.get_run(db, branch)
            if self.control(db, branch) != "failed":
                raise ValueError("Retry requires a failed run")
            db.execute("DELETE FROM run_control WHERE branch=?", (branch,))
            self.record(db, branch, run["completed"] + 1, "retry_requested", "Resume failed stage")

    def rollback(self, branch):
        """Simulate compensation of committed stages in reverse order."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = self.get_run(db, branch)
            steps = json.loads(run["plan"])["steps"]
            completed = run["completed"]
            if completed == len(steps):
                raise ValueError("Legacy retirement is irreversible in this model")
            if self.control(db, branch) == "rolled_back":
                return
            for item in reversed(steps[:completed]):
                self.record(db, branch, item["step"], "stage_compensated",
                            json.dumps({"stage": item["stage"], "simulated": True}))
            db.execute("UPDATE runs SET completed=0 WHERE branch=?", (branch,))
            db.execute("DELETE FROM approvals WHERE branch=?", (branch,))
            db.execute("INSERT OR REPLACE INTO run_control(branch,state) VALUES (?, 'rolled_back')", (branch,))
            self.record(db, branch, 0, "rollback_completed", "All simulated checkpoints compensated")

    def restart(self, branch):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.get_run(db, branch)
            if self.control(db, branch) != "rolled_back":
                raise ValueError("Restart requires a rolled-back run")
            db.execute("DELETE FROM run_control WHERE branch=?", (branch,))
            self.record(db, branch, 0, "restart_requested", "Synthetic run restarted")
            self.record(db, branch, 0, "preflight_passed", "Synthetic inventory validated")

    def report(self, branch, expected_digest=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            run = self.get_run(db, branch)
            if expected_digest is not None and run["digest"] != expected_digest:
                raise ValueError("Plan changed; use a new state database")
            steps = json.loads(run["plan"])["steps"]
            completed = run["completed"]
            next_step = steps[completed] if completed < len(steps) else None
            approved = next_step and db.execute(
                "SELECT 1 FROM approvals WHERE branch=? AND step=?", (branch, next_step["step"])
            ).fetchone()
            control = self.control(db, branch)
            status = (control if control != "ready" else "completed" if next_step is None else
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
    parser.add_argument("--inject-failure", action="store_true")
    parser.add_argument("action", choices=("init", "advance", "approve", "report", "retry", "rollback", "restart"))
    args = parser.parse_args()
    try:
        plan = build_plan(load_inventory(args.inventory), args.branch)
        engine = Engine(args.database, readonly=args.action == 'report')
        if args.inject_failure and args.action != "advance":
            raise ValueError("Failure injection requires advance")
        if args.action != 'report':
            engine.initialize(plan)
        if args.action == "approve":
            engine.approve(args.branch, args.actor or "")
        elif args.action == "advance":
            engine.advance(args.branch, inject_failure=args.inject_failure)
        elif args.action in {"retry", "rollback", "restart"}:
            getattr(engine, args.action)(args.branch)
        report = engine.report(args.branch, expected_digest=plan_digest(plan))
        report['changed'] = engine.changed
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
