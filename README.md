# BatchProof

[Download the latest release](https://github.com/vjyavatar/batchproof/releases/latest) · [Automated tests](https://github.com/vjyavatar/batchproof/actions)

**Your AI says it sent 100 messages. The database has 100 rows. Why are only 96 verified?**

One message appears twice. Another failed. One is pending. One is missing.
BatchProof checks each requested ID against independent records before your application reports completion.

Python 3.10+ · MIT · No runtime dependencies · Optional local model

## Try the failure in 30 seconds

```sh
python -m pip install git+https://github.com/vjyavatar/batchproof.git
batchproof --demo
```

The demo creates an in-memory SQLite database with synthetic outcomes. Expect exit code **1** and this summary, followed by the observation history.

```json
{
  "status": "REVIEW",
  "total": 100,
  "verified": 96,
  "review": {
    "97": "duplicate",
    "98": "conflict",
    "99": "pending",
    "100": "missing"
  }
}
```

## Connect an agent

1. Save the approved list **before** the worker starts. Give every batch a fresh run ID.
2. Let your worker perform the task. Keep the approved list and evidence source outside its control.
3. Run this check in the host application. Only display success if the check returns VERIFIED. Route exceptions and timeouts to review.

```python
from batchproof import verify

goals = [{"run": "job-42", "id": "order-7", "state": "shipped", "units": 2}]

# Stand-in for the fulfillment system. Replace with a bounded, read-only query.
records = [{"run": "job-42", "id": "order-7", "state": "shipped", "units": 1}]

def lookup(run, key):
    return [r for r in records if r["run"] == run and r["id"] == key]

report = verify(goals, lookup)
assert report["review"] == {"order-7": "conflict"}
```

The reader must return a list of all matching final records, including duplicates. Use a current-state view for event logs. Missing, pending and unavailable reads get up to three attempts by default. Verified records, duplicates, invalid responses, scope errors and conflicts stop immediately for that ID. No writes are retried. Set timeouts on your reader.

## Verify OpenBusinessGuard imports

Keep a trusted JSON list of normalized events before ingestion. Compare it with your local [OpenBusinessGuard](https://github.com/vjyavatar/openbusinessguard) events database after the import.

```sh
batchproof-obg expected.json --db merchant.db
```

Use [this sample manifest](examples/events.json) for the exact format. Supported events are payment.succeeded, payment.refunded and order.created. Amounts are integer minor units. Refund amounts represent cumulative snapshots. Supply the original occurred timestamp in Unix seconds.

The adapter opens SQLite read-only and compares all eight fields by immutable event ID. It checks **record persistence only**. A previous identical ingestion passes. It cannot prove a specific worker wrote the record, detect other IDs outside the manifest, verify provider settlement, or establish that a customer received a refund. Run it as a separate gate after ingestion. It does not change OpenBusinessGuard or contact providers.

To reproduce integration tests, place OpenBusinessGuard v0.8.0 on PYTHONPATH and run `python -m unittest -v`. CI checks out the exact upstream revision and requires the engine import.

## SQLite and CI

Save the goals array above as goals.json. Point the CLI at an existing database with an outcomes table containing run, id, state and any additional goal columns. Use TEXT for identifiers and state, INTEGER for counts, and index (run, id) for large tables.

```sh
batchproof goals.json --db fulfillment.db --rounds 3
```

Exit 0 means verified, 1 means review, 2 means configuration or input error. Database query errors produce unavailable observations. Treat **any nonzero exit** as a stop. Reports contain IDs and status history, so keep them private.

## Optional AI scheduling

Add `--model MODEL_NAME` to a database check with a locally installed Ollama model. When multiple IDs need another read, the model receives an ordered list of status labels and can prioritize indices. Invalid replies or connection failures revert to the original order. Python callers can supply `planner(status_by_id) -> list[str]` to reorder retries. This is experimental. Default scheduling is deterministic and avoids inference latency.

## Limits

- Evidence must be trustworthy. A fabricated manifest, reused run ID or stale source can give false assurance. The supplied goals define coverage. Unrequested IDs are outside scope.
- Each check observes one point in time. There is no cross-record snapshot, proof of causality or guarantee against later changes.
- Use flat strings, integers and booleans. SQLite stores booleans as integers, so use 0/1 goals there. Additional observed fields are ignored for equality but must have supported types. The reserved state pending cannot be a goal.
- This early release checks structured outcomes. It cannot assess the quality of free-form work or enforce a gate if your application ignores its result.

## Contribute

Run `python -m unittest -v` from a checkout. Useful contributions include read-only adapters, anonymized examples of false completion, and tests for delayed or conflicting evidence. Include a failing fixture and expected decision. Never post customer data or credentials.

Background reading includes [False Success in LLM Agents](https://arxiv.org/abs/2606.09863) and [OverclaimBench](https://arxiv.org/abs/2609.20812). The demo measures a constructed failure case, not model accuracy.
