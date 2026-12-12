"""Run the load generator inside Azure as a Container Apps job, next to the scorer.

Four copies each send a quarter of the target rate, with different seeds.
The job uses the scorer's image and pull identity.

  uv run python scripts/burst_job.py 1000 60
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile

RG, APP, JOB = "rg-risklens", "ca-risklens-scorer", "job-risklens-burst"
COPIES = 4


def az(*args: str) -> str:
    return subprocess.run(["az", *args], check=True, capture_output=True, text=True).stdout


def main() -> None:
    rps, seconds = int(sys.argv[1]), int(sys.argv[2])
    app = json.loads(az("containerapp", "show", "-g", RG, "-n", APP, "-o", "json"))
    container = app["properties"]["template"]["containers"][0]
    identity = next(iter(app["identity"]["userAssignedIdentities"]))
    url = f"https://{app['properties']['configuration']['ingress']['fqdn']}/v1/score"
    server = container["image"].split("/")[0]
    # Each replica picks its own seed from its host name, then prints one line.
    script = (
        'seed=$((400 + $(hostname | cksum | cut -d" " -f1) % 500)); '
        f"python -m risklens.generator.loadgen --url {url} --rps {rps // COPIES} "
        f"--duration {seconds} --seed $seed --max-conn 300 --out /tmp/r.json >/dev/null && "
        'python -c "import json;print(\'RESULT \'+json.dumps(json.load(open(\'/tmp/r.json\'))))"'
    )
    spec = {
        "location": app["location"],
        "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity: {}}},
        "properties": {
            "environmentId": app["properties"]["managedEnvironmentId"],
            "workloadProfileName": "Consumption",
            "configuration": {
                "triggerType": "Manual",
                "replicaTimeout": seconds + 300,
                "replicaRetryLimit": 0,
                "manualTriggerConfig": {"parallelism": COPIES, "replicaCompletionCount": COPIES},
                "registries": [{"server": server, "identity": identity}],
            },
            "template": {
                "containers": [
                    {
                        "name": "loadgen",
                        "image": container["image"],
                        "command": ["sh", "-c", script],
                        "resources": {"cpu": 2.0, "memory": "4Gi"},
                    }
                ]
            },
        },
    }
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        json.dump(spec, f)  # JSON is valid YAML
    az("containerapp", "job", "create", "-g", RG, "-n", JOB, "--yaml", f.name)
    print(az("containerapp", "job", "start", "-g", RG, "-n", JOB, "--query", "name", "-o", "tsv"))


if __name__ == "__main__":
    main()
