#!/usr/bin/env bash
set -euo pipefail
BRANCH_CODE=${BRANCH_CODE:-S001}
RUNNER_TEMP=${RUNNER_TEMP:-$(mktemp -d)}
ansible-playbook -i localhost, migrate_sucursales.yml --syntax-check
ansible-playbook -i localhost, migrate_sucursales.yml -e "migration_branch=$BRANCH_CODE"
mkdir -p artifacts
python -m migrationops.planner --branch "$BRANCH_CODE" > artifacts/migration-plan.json

run() { python -m migrationops.engine --database artifacts/state.db --branch S001 "$@"; }
run init
run advance
run advance
run advance | python -c 'import json,sys; assert json.load(sys.stdin)["status"] == "awaiting_approval"'
run approve --actor demo-cutover-reviewer
for step in 3 4 5; do run advance; done
run advance | python -c 'import json,sys; assert json.load(sys.stdin)["status"] == "awaiting_approval"'
run approve --actor demo-retirement-reviewer
run advance
run report > artifacts/migration-report.json
python -c 'import json; r=json.load(open("artifacts/migration-report.json")); assert r["status"] == "completed" and len(r["events"]) == 9'

run() { python -m migrationops.engine --database artifacts/recovery.db --branch S002 "$@"; }
run init
run advance
run advance --inject-failure | python -c 'import json,sys; assert json.load(sys.stdin)["status"] == "failed"'
run retry
run advance
run approve --actor demo-reviewer
run advance
run advance --inject-failure
run rollback
run report > artifacts/recovery-report.json
python -c 'import json; r=json.load(open("artifacts/recovery-report.json")); assert r["status"] == "rolled_back" and [e["step"] for e in r["events"] if e["action"] == "stage_compensated"] == [3,2,1]'

ansible-playbook -i localhost, simulate.yml --syntax-check
role() {
  ansible-playbook -i localhost, simulate.yml -e migration_branch=S050 -e "migration_state_dir=$RUNNER_TEMP/migrationops-role" "$@"
}
role -e migration_action=init
role -e migration_action=advance
role -e migration_action=advance
role -e migration_action=advance
role -e migration_action=report --check
if role -e migration_action=advance --check; then
  echo "Mutating action unexpectedly accepted in check mode"
  exit 1
fi
role -e migration_action=approve -e migration_actor=demo-reviewer
role -e migration_action=advance -e migration_inject_failure=true
role -e migration_action=rollback
role -e migration_action=report
python -m migrationops.engine --database "$RUNNER_TEMP/migrationops-role/state.db" --branch S050 report > artifacts/ansible-report.json
python -c 'import json; r=json.load(open("artifacts/ansible-report.json")); assert r["status"] == "rolled_back" and r["completed_steps"] == 0 and not r["changed"]'

batch() { python -m migrationops.batch --database artifacts/batch.db --all --workers 4 "$@"; }
set +e
batch --fail S002:2 > artifacts/batch-failure-report.json
status=$?
set -e
test "$status" = 1
python -c 'import json; r=json.load(open("artifacts/batch-failure-report.json")); assert r["counts"] == {"awaiting_approval":3,"failed":1}'
python -m migrationops.engine --database artifacts/batch.db --branch S002 retry
batch > artifacts/batch-report.json
python -c 'import json; r=json.load(open("artifacts/batch-report.json")); assert r["counts"] == {"awaiting_approval":4}'
