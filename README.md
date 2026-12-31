# Cloud delegation

A Python 3.11+ package for submitting independent tasks and collecting results on a different machine. Install a trusted checkout with `python -m pip install .`. Runtime uses only the standard library.

## Two workers

The launcher creates one remote session per key. For GitHub Actions, give this step the ID `submit` and expose `steps.submit.outputs.matrix` as a job output.

```python
import json, os
from cloud_delegation import Task, launch, matrix
from cloud_delegation.codex import CodexCloud, login

provider = CodexCloud(os.environ["CLOUD_ENV"], os.environ["MODEL"], "low")
tasks = [Task("check", "Write a JSON object containing the Python version to /tmp/result.json.")]
with login(os.environ.pop("LOGIN_JSON")):
    rows = launch(provider, tasks)
with open(os.environ["GITHUB_OUTPUT"], "a") as output:
    print("matrix=" + json.dumps(matrix(rows)), file=output)
```

Use `strategy.matrix: ${{ fromJSON(needs.launch.outputs.matrix) }}` with `fail-fast: false`. Set the collector's RECEIPT environment variable to `${{ toJSON(matrix) }}`. Install the same package and provider CLI in each job. Keep credentials in step secrets.

```python
import json, os
from cloud_delegation import Receipt, collect
from cloud_delegation.codex import CodexCloud, login

receipt = Receipt(**json.loads(os.environ["RECEIPT"]))
provider = CodexCloud(os.environ["CLOUD_ENV"], os.environ["MODEL"], "low")
with login(os.environ.pop("LOGIN_JSON")):
    result = collect(provider, receipt)
# Validate the result against the caller's schema before using it.
```

The Codex adapter targets CLI 0.180.0 on Linux. Supply a ChatGPT login JSON through LOGIN_JSON. It uses a temporary home without a refresh token. Keep the access token valid through collection. Each task must write its result to the configured result_file. Collection initiates a read-only request on the same thread, polling an active turn. Set job timeouts. Detaching does not cancel remote work.

## Other providers

Implement the Provider protocol or pass a trusted executable to `CommandProvider("service", ("/opt/service-bridge",))` from `cloud_delegation.command`. Configure its environment and credentials separately. Never accept executable names from dispatch inputs.

| Operation appended to argv | JSON on stdin | JSON on stdout |
| --- | --- | --- |
| start | {"key":"check","prompt":"..."} | {"handle":"jobs/42"} |
| collect | {"handle":"jobs/42"} | Application result |

Start returns only after acknowledgement. Collect owns waiting and provider-specific retries. Handles must be printable, unique, non-secret identifiers. A failed or duplicate submission leaves a null handle. Inspect provider history before retrying uncertain submissions. Launch never resubmits. Treat results as untrusted data. Never publish raw replies or credentials by default.

Run `python3 -m unittest` for offline contract and adapter checks.
