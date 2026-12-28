# BatchProof

[Take the refund challenge](https://batchproof.celesys.ai/refunds/) · [Verify all three cases locally](spring-ai/README.md#refund-challenge)

[Java 21 + Spring AI quickstart](https://github.com/vjyavatar/batchproof/tree/main/spring-ai) · Run four checkout scenarios with both Python MCP servers. [Watch local agent decisions](https://github.com/vjyavatar/batchproof/tree/main/spring-ai#live-monitor) or [configure optional model advice](spring-ai/GATEWAY.md). No API key required.

[Try the interactive demo](https://batchproof.celesys.ai/) · [Watch the 24-second walkthrough](https://batchproof.celesys.ai/BatchProof-Short.mp4)

[Download the latest release](https://github.com/vjyavatar/batchproof/releases/latest) · [Automated tests](https://github.com/vjyavatar/batchproof/actions)

**Your AI says it sent 100 messages. The database has 100 rows. Why are only 96 verified?**

One message appears twice. Another failed. One is pending. One is missing.
BatchProof checks each requested ID against independent records before your application reports completion.

Python 3.10+ · MIT · No runtime dependencies · Optional local model

## Try the failure in 30 seconds

```sh
python -m pip install batchproof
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

## Try the public MCP server

Add `https://batchproof-mcp.onrender.com/mcp` as a **Streamable HTTP** server in your MCP client. No API key. The free host can take about a minute to wake. [Check availability](https://batchproof-mcp.onrender.com/healthz) or [try the browser demo](https://batchproof.celesys.ai/#mcp).

| Ask your assistant | Expected result |
| --- | --- |
| Call `check_batch_indices` with expected_count 4 and completed [1,2,2,4]. | 2 is duplicated and 3 is missing. |
| Compare `batchproof_demo` scenarios mixed and updated. | 96 then 97 verified, without resending. |
| Call `openbusinessguard_demo` with scenario amount_mismatch. | A synthetic 1,200-cent order and 900-cent payment disagree. |

This shared public sandbox accepts sample scenarios and anonymous positions only. Never send private identifiers, secrets or transaction data. A list check cannot establish real delivery. Use the local server for private work.

[BatchProof source](https://github.com/vjyavatar/batchproof) · [OpenBusinessGuard source](https://github.com/vjyavatar/openbusinessguard)

## Agent integrations in 0.3.0

Install one extra on Python 3.12. Use a separate environment per framework if their dependencies conflict.

```sh
python -m pip install "batchproof[mcp]"
# From a source checkout, in a fresh working directory:
python examples/demo_db.py
batchproof-mcp goals.json --db demo.db
```

The last command starts a local stdio MCP server. Configure your client with command **batchproof-mcp** and arguments **/absolute/path/goals.json**, **--db**, **/absolute/path/demo.db**. Call **verify_batch** with an empty object. The demo returns REVIEW with 96 verified records. To exercise an actual MCP client from the checkout run `python check_adapter.py mcp` instead of launching the server manually.

For a framework, install the matching extra (openai, langchain or crewai). Pass the returned tool in your agent's tools list.

```python
from batchproof_tools import openai_tool, langchain_tool, crewai_tool
tools = [openai_tool("goals.json", "demo.db")]
# Or substitute langchain_tool or crewai_tool above.
```

All four use the generic outcomes schema below. The host fixes the manifest at startup. Each call reads SQLite afresh and returns counts without IDs. Keep files outside the agent's write permissions. Only your application should decide whether to display success. Use the CLI exit code independently, since a model can ignore a tool. No model API calls are required for the tool tests.

## JavaScript SDK and interactive demo

Install from a tagged GitHub release with `npm install github:vjyavatar/batchproof#v0.3.4`. Node 20+ or a modern browser can import the ES module. Use flat JSON with safe integers. Retry delay is in milliseconds.

```js
import {verify} from "@vjyavatar/batchproof"
const goals = [{run:"batch1", id:"m1", state:"sent"}]
const records = [{run:"batch1", id:"m1", state:"failed"}]
const result = await verify(goals, (run,id) =>
  records.filter(row => row.run === run && row.id === id))
console.log(result.review) // {m1: "conflict"}
```

From a checkout run `python -m http.server 8080 --bind 127.0.0.1 --directory docs` and open http://127.0.0.1:8080 to simulate delayed and conflicting records. All sample data stays in your browser.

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

## Catch changes during retries

The SQLite CLI, bound tools and OpenBusinessGuard import check re-read every
target in one fresh read transaction before reporting success. An incomplete
or unavailable snapshot blocks success. This adds one lookup per target.
A final read cannot prevent a change after the snapshot.

Custom Python readers opt in with `verify(goals, read, final_snapshot=snapshot)`.
The callback receives the run and a tuple of all IDs. Return a dict with
exactly those IDs mapped to lists of rows from a single consistent view.
Use empty lists for missing IDs. In JavaScript pass the option `finalSnapshot`
and return a Map. Without a callback a custom reader retains polling semantics.
Provide a trusted snapshot reader, since the library cannot enforce isolation
inside a caller-provided adapter.

### Python verification metrics

The Python report includes a separate `metrics` object with aggregate counts
and a fixed snapshot label. It excludes IDs, row contents and exception text.
The complete report still includes private per-ID history. No telemetry is sent.

```python
report = verify(goals, read, final_snapshot=snapshot)
print(report["metrics"])
# Two targets, one retry and a late duplicate at the final check
# {'poll_rounds': 2, 'poll_reads': 3, 'retry_reads': 1,
#  'final_snapshot': 'review', 'snapshot_checked': 2}
```

`poll_reads` counts all reader calls, including failures. `retry_reads` counts
the calls after round one. Neither includes the snapshot. `snapshot_checked`
counts targets compared in a complete final snapshot. The outcome is
`disabled` without a callback, `skipped` for unresolved polling results,
`unavailable` for an exception or malformed snapshot envelope, `review` for
a nonmatching row set, or `verified` if every target passed. Use the top-level
`status` for the release decision.

## Optional AI scheduling

Add `--model MODEL_NAME` to a database check with a locally installed Ollama model. When multiple IDs need another read, the model receives an ordered list of status labels and can prioritize indices. Invalid replies or connection failures revert to the original order. Python callers can supply `planner(status_by_id) -> list[str]` to reorder retries. This is experimental. Default scheduling is deterministic and avoids inference latency.

## Limits

- Evidence must be trustworthy. A fabricated manifest, reused run ID or stale source can give false assurance. The supplied goals define coverage. Unrequested IDs are outside scope.
- Each check observes one point in time. Custom readers without a snapshot can observe different moments. There is no proof of causality or guarantee against later changes.
- Use flat strings, integers and booleans. SQLite stores booleans as integers, so use 0/1 goals there. Additional observed fields are ignored for equality but must have supported types. The reserved state pending cannot be a goal.
- This early release checks structured outcomes. It cannot assess the quality of free-form work or enforce a gate if your application ignores its result.

## Contribute

Run `python -m unittest -v` from a checkout. Useful contributions include read-only adapters, anonymized examples of false completion, and tests for delayed or conflicting evidence. Include a failing fixture and expected decision. Never post customer data or credentials.

Background reading includes [False Success in LLM Agents](https://arxiv.org/abs/2606.09863) and [OverclaimBench](https://arxiv.org/abs/2609.20812). The demo measures a constructed failure case, not model accuracy.

## Runtime agents and business dashboard

Seven literal agents run on demand: Review lead, Business analyst, Guardrails reviewer, Developer, Harness engineer, QA engineer, and Evaluator. Installing BatchProof does not start a background service, and the default remains on-demand. Run them with the batchproof-harness command, or call list_agents and run_agent_team on the local MCP server. The harness uses the same exit codes as `batchproof`: 0 for `VERIFIED`, 1 for `REVIEW` or `BLOCKED`, and 2 for a bad manifest or input error. Only `VERIFIED` allows success. A process rubric score of 100 does not mean the batch passed.

## Synthetic ecommerce batches

`batchproof-ecommerce-sim --cases 200 --seed 7 --json` builds disposable SQLite batches for fulfilments, split shipments, refunds, returns, chargebacks, refund reversals, revised orders and split captures. Faults are missing, duplicated, pending, conflicting or partly completed items. Clean cases are included so false alarms are visible. Incomplete evidence stays `REVIEW`. This drill does not move money, does not copy OpenBusinessGuard's payment-total or deadline rules, and is not live merchant certification.

An optional daily schedule is available and stays **off** unless you turn it on. It does not change the default max_cycles of 2 (hard cap 5). Scheduled runs stay read-only, make no network calls by default, and never dispatch money.

```sh
# Check status (off until you enable it)
batchproof-harness --schedule-status

# Turn the optional daily schedule on
batchproof-harness --enable-daily-schedule

# Cron or a copied GitHub Actions job can then invoke one run.
# If the schedule is still off, --run-scheduled skips and writes nothing.
batchproof-harness --run-scheduled --manifest goals.json --db fulfillment.db --trace-dir traces

# Turn it off again
batchproof-harness --disable-daily-schedule
```

Example crontab entry (runs only after you enable the schedule):

```cron
15 6 * * * cd /path/to/project && batchproof-harness --run-scheduled --manifest goals.json --db fulfillment.db --trace-dir traces
```

Example GitHub Actions job you can copy into your own workflow. Do not add this unless you want daily runs:

```yaml
on:
  schedule:
    - cron: "15 6 * * *"
jobs:
  daily-batchproof:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install batchproof
      - run: batchproof-harness --enable-daily-schedule
      - run: batchproof-harness --run-scheduled --manifest goals.json --db fulfillment.db --trace-dir traces
```

The recorded tau-bench retail dashboard is at [docs/applications/dashboard/index.html](docs/applications/dashboard/index.html). It shows the saved 20-order traces in docs/applications/dashboard/traces/, plus a daily token-usage section for a measured 1,000-order run. Those token counts are character estimates, `max(1, (len(text)+3)//4)`, on the deterministic route, not model-reported paid-model usage. The applications-page team walkthrough is still an educational replay.
