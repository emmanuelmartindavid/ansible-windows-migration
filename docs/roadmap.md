# MigrationOps roadmap

This is a synthetic, offline portfolio lab inspired by a historical five-stage Windows Server migration workflow. The original PowerShell scripts and production inventory are not included. Do not connect this public repository to corporate networks or self-hosted production runners.

1. Safe inventory and deterministic planning; hosted CI; no network operations.
2. Persistent simulation state machine with preflight, stage evidence and resumability.
3. Failure injection, compensation/rollback simulation and irreversible retirement gate.
4. Ansible localhost orchestration and tests (no remote Windows execution).
5. Batch scheduling and structured reports.
6. Reproducible scale exercise, architecture documentation and stable portfolio release.

All implementation phases are present; CI evidence and release publication determine completion.

Acceptance: strict validation, synthetic IP addresses only, no credentials, no real infrastructure changes, passing automated checks. Production execution and validation of historical PowerShell scripts are explicitly out of scope.
