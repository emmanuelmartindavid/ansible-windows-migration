# MigrationOps — Windows migration orchestration lab

[![Offline validation](https://github.com/emmanuelmartindavid/ansible-windows-migration/actions/workflows/migrate.yml/badge.svg?branch=main)](https://github.com/emmanuelmartindavid/ansible-windows-migration/actions/workflows/migrate.yml)

A public, offline portfolio project inspired by the historical orchestration of 500+ Windows Server migrations to Hyper-V / Windows Server 2019 using Ansible and CI/CD.

**Scope:** synthetic planning and local simulation only. The original production scripts and real inventory are not included. This repository must not be attached to corporate networks or production self-hosted runners.

## Architecture

The planner validates unique branch-specific host aliases and documentation-only IP addresses, then generates a six-stage plan: backup/switch, database and DHCP, network cutover, applications, acceptance, and separately approved legacy retirement. The plan is executed only as simulated stages by a SQLite-backed state engine, never against actual hosts. There are no Windows commands or network connections.

## Run locally

```sh
python -m unittest discover -s tests -v
python -m migrationops.planner --branch S001
```

## Durable simulation

```sh
mkdir -p artifacts
python -m migrationops.engine --database artifacts/state.db --branch S001 init
python -m migrationops.engine --database artifacts/state.db --branch S001 advance
python -m migrationops.engine --database artifacts/state.db --branch S001 advance
python -m migrationops.engine --database artifacts/state.db --branch S001 report
python -m migrationops.engine --database artifacts/state.db --branch S001 approve --actor demo-reviewer
python -m migrationops.engine --database artifacts/state.db --branch S001 advance
```

Each invocation of advance commits at most one simulated stage. Subsequent invocations resume the saved checkpoint. Network cutover and legacy retirement require separate approvals for their exact next stage. SQLite serializes concurrent state updates; plan changes require a fresh database. The actor is a self-declared demo label, not authenticated identity or a production approval mechanism. Audit events and stage checkpoints are committed together. The simulator supports deterministic failure injection. A failed stage blocks further execution until explicitly retried or rolled back. Failed approval-gated stages require fresh approval. Rollback records compensation in reverse checkpoint order, clears approvals and blocks progress until restart. Retirement is irreversible in this model.

```sh
python -m migrationops.engine --database artifacts/state.db --branch S002 advance --inject-failure
python -m migrationops.engine --database artifacts/state.db --branch S002 retry
python -m migrationops.engine --database artifacts/state.db --branch S002 advance
python -m migrationops.engine --database artifacts/state.db --branch S002 rollback
python -m migrationops.engine --database artifacts/state.db --branch S002 restart
```

All compensation is simulated and transactional. This does not establish the correctness of rollback scripts against Windows servers.

For the local Ansible wrapper, use Python 3.12+ and install ansible-core:

```sh
python -m pip install 'ansible-core>=2.20,<3'
ansible-playbook -i localhost, migrate_sucursales.yml -e migration_branch=S001
```

## Ansible orchestration

The reusable local-only role wraps the persistent engine. No simulated host is contacted, and the database is stored on the control node.

```sh
ansible-playbook -i localhost, simulate.yml -e migration_branch=S050 -e migration_action=init
ansible-playbook -i localhost, simulate.yml -e migration_branch=S050 -e migration_action=advance
ansible-playbook -i localhost, simulate.yml -e migration_branch=S050 -e migration_action=report --check
```

Run advance once per stage; approval, retry, rollback and restart are explicit actions. Supply migration_actor for approve and migration_inject_failure=true for failure injection on advance. Check mode permits report only, with a pre-existing initialized database. The report command never initializes a database; its change flag is false. The plan fingerprint includes synthetic host addresses. Use a fresh database when the plan changes.

## Batch orchestration

```sh
python -m migrationops.batch --database artifacts/batch.db --all --workers 4
python -m migrationops.batch --database artifacts/batch.db --region region_demo_a --workers 2
python -m migrationops.batch --database artifacts/failure.db --all --workers 4 --fail S002:2
```

Select exact branch codes (repeat --branch), one region or the entire synthetic inventory. Each worker advances its branch until an approval gate, failure or completion; the scheduler never approves on behalf of an operator. Resume by rerunning the batch after explicit approvals or retry actions. Concurrency is limited to 1–16 workers per invocation, with SQLite serializing short state transactions. Failed branches do not block unrelated branches. JSON reports distinguish failed, awaiting approval, completed and internal errors. Exit code 1 indicates failed or errored branches, not ordinary approval gates. This is not a distributed scheduler; use a single batch invocation per database, with no concurrent external stage mutations.

## Reproducible scale exercise

```sh
python -m migrationops.scale --branches 500 --workers 8 --output artifacts
```

Generates 500 synthetic branches and 1,000 unique RFC 3849 documentation addresses, then runs four waves with ten injected failures, five retries, five simulated rollbacks and explicitly staged synthetic approval fixtures. The expected outcome is 495 completed and five rolled-back branches. It checks stage counts, approval checkpoints and compensation evidence. State is disposable; JSON and CSV contain actual measured results and elapsed time, not estimates. This is a SQLite simulation benchmark, not a measured Windows migration throughput result.

See [architecture and demo](docs/demo.md) for a guided review.

CI uses GitHub-hosted runners and publishes JSON plan, execution, recovery, Ansible, batch and scale reports plus CSV evidence. It never uses vault credentials, WinRM, production inventory or external notification services.

See [roadmap](docs/roadmap.md) for planned state, recovery and reporting features. The historical migration experience is distinct from this synthetic lab; real-world rollback and script behavior are not validated by these tests.
