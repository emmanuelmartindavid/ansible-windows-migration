# Architecture and reviewer walkthrough

```mermaid
flowchart LR
  I[Synthetic inventory] --> P[Plan validator]
  P --> E[Transactional engine]
  A[Ansible localhost role] --> E
  B[Bounded batch scheduler] --> E
  E --> S[(SQLite checkpoints)]
  E --> L[Audit events]
  L --> R[JSON and CSV reports]
  C[Explicit simulated approval] --> E
```

## Review in five steps

1. Clone the repository and run `python -m unittest discover -s tests -v`.
2. Generate a plan: `python -m migrationops.planner --branch S001`.
3. Install Ansible as documented in README.md and run `bash scripts/verify_simulation.sh`. It uses disposable databases and writes report artifacts.
4. Run `python -m migrationops.scale --branches 500 --workers 8 --output artifacts`.
5. Inspect scale-report.json and scale-report.csv. Compare checkpoints, recovery counts, and the final outcome against the documented scenario.

The simulator separates policy from orchestration: the engine owns sequencing, approvals and transactions; Ansible and the batch scheduler call the same engine. The batch scheduler never automatically approves pending gates. The scale scenario uses explicit fixture approvals exclusively on a temporary synthetic database.

## Boundaries

No Windows hosts or corporate networks are contacted. Historical production scripts are not distributed or tested here. No authenticated operator identity, distributed locking, real network cutover or backup validation is claimed. SQLite serializes writes on one local machine. The lab's audit trail is not tamper-proof. Python and Ansible dependencies require routine maintenance.
