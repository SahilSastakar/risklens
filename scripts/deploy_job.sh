#!/usr/bin/env bash
# Copy the notebooks and the dbt project into the workspace, then create or update
# the pipeline job from lakehouse/jobs/pipeline.json. Needs a logged in databricks CLI.
set -euo pipefail
cd "$(dirname "$0")/.."

me="$(databricks current-user me -o json | python3 -I -c 'import sys,json; print(json.load(sys.stdin)["userName"])')"
root="/Workspace/Users/$me/risklens"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

mkdir -p "$stage/notebooks" "$stage/dbt"
cp lakehouse/notebooks/*.py "$stage/notebooks/"
(cd lakehouse/dbt/risklens && tar --exclude=target --exclude=logs --exclude=dbt_packages --exclude=.user.yml -cf - .) | tar -xf - -C "$stage/dbt"
databricks workspace mkdirs "$root"
databricks workspace import-dir "$stage" "$root" --overwrite >/dev/null

spec="$(sed "s|ROOT|$root|g" lakehouse/jobs/pipeline.json)"
job_id="$(databricks jobs list --name risklens-pipeline -o json | python3 -I -c 'import sys,json; j=json.load(sys.stdin) or []; print(j[0]["job_id"] if j else "")')"
if [[ -z "$job_id" ]]; then
  job_id="$(databricks jobs create --json "$spec" -o json | python3 -I -c 'import sys,json; print(json.load(sys.stdin)["job_id"])')"
else
  databricks jobs reset --json "{\"job_id\": $job_id, \"new_settings\": $spec}"
fi
echo "job $job_id"
