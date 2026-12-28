# BatchProof design notes for coding agents

These notes are for anyone, human or coding agent, changing BatchProof. They record the rules the code on `main` (after merging pull requests #1, #2 and #3; package version 0.3.3) already follows, so a change does not quietly break them.

The shape follows the DESIGN.md idea from VoltAgent/awesome-design-md: one plain Markdown file an agent reads before editing, with the rules stated up front. The structure follows system-design-primer and system-design-101: say what goes in, what comes out, what each part does, and what the system refuses to do. The diagrams are in `docs/workflow.md`.

## What BatchProof is

BatchProof is a read-only batch verification tool, written in Python with no runtime dependencies. It answers one question: did every item in a batch really finish, exactly once, in the expected state?

It compares an approved manifest (the list of expected items) against independent records, item by item. It never writes to the database, never resends, and never repairs anything. Only the calling application decides whether to show success.

### What it catches

Each item ends with one observation. Anything other than `verified` goes into `review`.

| Observation | Meaning | Retried? |
| --- | --- | --- |
| `verified` | Exactly one matching row, same run, same fields, expected state | No |
| `duplicate` | More than one row for the same run and ID | No |
| `missing` | No row for this ID | Yes, up to `rounds` |
| `pending` | The row is still in state `pending` (waiting) | Yes, up to `rounds` |
| `unavailable` | The reader raised an error, such as a timeout | Yes, up to `rounds` |
| `conflict` | A field or the final state disagrees with the goal | No |
| `wrong_scope` | The row belongs to another ID or run | No |
| `invalid` | The reader returned something that is not a valid row list | No |

The overall status is `VERIFIED` only when every item is `verified`. Otherwise it is `REVIEW`.

### Entry points on `main`

- `batchproof` command line: `batchproof --demo`, or `batchproof goals.json --db data.db`. Exit 0 means verified, 1 means review, 2 means input or configuration error.
- Python `verify(goals, read, ...)` and the JavaScript `verify` in `docs/batchproof.js`.
- `batchproof-obg`: checks that OpenBusinessGuard stored the expected events. It checks persistence only.
- Local MCP server `batchproof-mcp goals.json --db data.db` over stdio. Tools: `verify_batch`, `list_agents`, `run_agent_team`.
- Framework tools from `batchproof_tools`: `openai_tool`, `langchain_tool`, `crewai_tool`.
- Public remote MCP sandbox at `https://batchproof-mcp.onrender.com/mcp` (Streamable HTTP). Tools: `batchproof_demo`, `check_batch_indices`, `openbusinessguard_demo`.
- Seven runtime agents in `batchproof_agents.py`, run on demand by `batchproof-harness` or by `run_agent_team`. The harness requires `--manifest` and `--db` together, and rejects combining `--demo` with those paths. Harness exit 0 means `VERIFIED`, 1 means `REVIEW` or `BLOCKED`, and 2 means a bad manifest or input error.
- Synthetic ecommerce batch simulation in `batchproof_ecommerce.py`, run with `batchproof-ecommerce-sim`. It checks fulfilment, refund, chargeback, return, revised-order and capture batches with synthetic data only.
- An optional daily schedule in `batchproof_schedule.py`. It stays off unless a user enables it.
- A Java 21 Spring AI demo in `spring-ai/`.

## Rules a change must keep

1. **Verification stays read-only.** SQLite is opened with `mode=ro`, `PRAGMA query_only=ON` and `PRAGMA trusted_schema=OFF` (`batchproof.py` `main`, `batchproof_tools.bind`, `batchproof_obg.check`, the Developer agent). Never add an INSERT, UPDATE, DELETE, resend, or repair step to a verification path.
2. **Only `VERIFIED` allows success.** Duplicates, missing items, waiting (pending) items, conflicts, scope errors, invalid reads and unavailable reads all lead to `REVIEW`. Do not turn any of them into a pass.
3. **Fail closed.** A reader error becomes `unavailable`. A missing, incomplete or failing final snapshot becomes `REVIEW` (`test_snapshot.py`). A snapshot must never erase a conflict that polling already found.
4. **The manifest is fixed by the host.** `bind` loads the manifest once at startup, and the tool takes no arguments, so the agent being checked cannot change the scope. Keep the manifest and database outside that agent's write permissions.
5. **Reject bad manifests.** Empty manifests, duplicate IDs, a goal in state `pending`, more than one run, duplicate JSON keys, and unsupported field types raise `ValueError`. The command line turns that into exit 2.
6. **A model may only reorder retries.** The optional planner (local Ollama through `--model`, or a caller-supplied `planner`) can change the order of retries. It cannot add, drop or decide an item. If it returns a different set, BatchProof falls back to the original order (`test_cannot_skip`). The verdict stays deterministic.
7. **Local MCP is for private work. The remote MCP is a public sandbox.** The remote server accepts synthetic scenarios and anonymous indices only. Never send private identifiers, secrets or transaction data to it. Do not add tools to the hosted server that read a user's database.
8. **The seven agents run on demand by default.** Installing BatchProof does not start a timer. An optional daily schedule is on `main` after pull request #1. It stays off unless a user turns it on with `batchproof-harness --enable-daily-schedule`. `--run-scheduled` skips when the schedule is still disabled.
9. **The agent loop is bounded.** Default `max_cycles` is 2, and the orchestrator caps it at 5.
10. **Output guardrails stay on.** Each agent step is checked for secret patterns and for claims of a write action (`check_output_guardrails`).
11. **Reports and traces are private.** The full report has per-ID history, and traces hold sample IDs and the database path. The `metrics` object is the aggregate part that leaves IDs out.
12. **Say what is not proven.** A check observes one point in time. It cannot prove causality, stop later writes, or judge free-form work. Do not describe BatchProof as a guarantee of delivery.
13. **Do not merge unrelated branches, publish, or deploy from a quality pass.** Pull requests #1 and #2 are merged. The `spring-ai-commerce-demo` branch is an older demo that `main` already replaced; leave it unmerged. Leave `commerce-review-010` unmerged as well.

## Local and remote MCP

| | Local `batchproof-mcp` | Remote `https://batchproof-mcp.onrender.com/mcp` |
| --- | --- | --- |
| Transport | stdio | Streamable HTTP |
| Data | Your own manifest and SQLite database | Synthetic scenarios and anonymous indices |
| Tools | `verify_batch`, `list_agents`, `run_agent_team` | `batchproof_demo`, `check_batch_indices`, `openbusinessguard_demo` |
| Output | Counts and issue counts, no IDs (`verify_batch`) | Synthetic results, marked `synthetic` or scoped to supplied indices |
| Registry | Command `batchproof-mcp` | Listed in `server.json` as `io.github.vjyavatar/batchproof` 0.3.3 |

Both are supported. Use the local server for real records.

## Where behavior lives

| Part | File | Notes |
| --- | --- | --- |
| Core comparison and polling | `batchproof.py` | `validate`, `compare`, `verify`, `sqlite_reader`, `sqlite_snapshot`, `demo`, `local_planner` |
| Bound tools and local MCP | `batchproof_tools.py` | Freezes the manifest, opens a fresh read-only connection per call |
| OpenBusinessGuard import check | `batchproof_obg.py` | Eight-field comparison by event ID |
| Seven agents and traces | `batchproof_agents.py` | Orchestrator, guardrails, trace recorder |
| Harness command | `batchproof_harness.py` | `--demo`, `--manifest`/`--db`, `--eval`, `--list-agents`, `--list-traces`, optional schedule flags |
| Optional daily schedule | `batchproof_schedule.py` | Off unless enabled; scheduled runs stay read-only |
| Ecommerce batch simulation | `batchproof_ecommerce.py` | Synthetic fulfilment, refund, chargeback, return, revision and capture batches |
| Evaluation suite | `batchproof_eval.py` | Two built-in cases: clean batch and mixed four faults |
| Model gateway | `batchproof_ai_gateway.py` | Deterministic route by default, cache, rate limit, optional local Ollama |
| Public sandbox | `hosted/server.py`, `hosted/smoke.py` | Three read-only tools |
| JavaScript SDK and demo | `docs/batchproof.js`, `docs/index.html` | Same comparison rules in the browser |
| Workflow diagrams | `docs/workflow.md` | Mermaid diagrams for verification, MCP, and the seven agents |
| Architecture page | `docs/architecture/batchproof/index.html` | Step list of the seven agents, no Mermaid diagram |
| Dashboard | `docs/applications/dashboard/` | Recorded traces and daily token-usage figures |
| Java demo | `spring-ai/` | Calls the local MCP servers |

## The seven runtime agents

Each cycle runs in this order, then the Review lead reflects:

1. **Review lead** (`review_lead`) plans the check: item count, runs, database path and cycle budget.
2. **Business analyst** (`business_analyst`) turns the manifest into acceptance criteria.
3. **Guardrails reviewer** (`guardrails_reviewer`) checks that the database exists, opens it read-only, measures `query_only` and `trusted_schema`, confirms writes are blocked, and applies the same manifest rules as `verify`. A failure stops the run as `BLOCKED`.
4. **Developer** (`developer`) runs `verify` on a read-only connection with the final snapshot, and writes a read-only fix plan for each flagged item.
5. **Harness engineer** (`harness_engineer`) replays a late duplicate in a disposable database and checks that the final snapshot catches it.
6. **QA engineer** (`qa_engineer`) checks that a read-only fingerprint of the database, WAL sidecar and outcomes rows did not change, that verified plus flagged equals total, and that the replay passed.
7. **Evaluator** (`evaluator`) scores 25 points each for the precheck, unchanged fingerprint, consistent totals and the replay. The score is a process checklist. A 100 does not mean the batch passed. `release_ready` is true only when the batch is `VERIFIED`. With expected issues, it also reports precision and recall.

The Review lead then returns `APPROVE_VERIFIED`, `REFINE_NEXT_CYCLE` (only while cycles remain and there is a pending item or QA failed), or `HOLD_FOR_HUMAN_REVIEW`.

## How to check a change

```bash
python -m unittest -v
npm test
python -m unittest discover -s qa -v   # needs mcp and OpenBusinessGuard on PYTHONPATH
```

Results on this change, Python 3.12.3, Node 22.24.0:

- `python -m unittest -v`: 42 tests, OK, 1 skipped without OpenBusinessGuard; 42 tests, OK, none skipped with OpenBusinessGuard v0.8.1 (`b765ba0`) on `PYTHONPATH`.
- `npm test`: 4 passed.
- `qa/` commerce suite: 7 tests, OK.
- `batchproof-ecommerce-sim --cases 1000 --seed 7`: 658 fault cases caught, 0 missed, 304 clean cases with 0 false alarms, 38 incomplete-evidence cases held back.
- Earlier quality review on `9d4b58e`, Python 3.13.5, Node 24.24.0: 19 tests, OK, 1 skipped; with OpenBusinessGuard v0.8.1 (`b765ba0`) on `PYTHONPATH`: 19 tests, OK, none skipped. `qa/` commerce suite: 7 tests, OK. Local MCP adapter check `check_adapter.py mcp`: passed, REVIEW with 96 of 100 verified.
- Spring AI Java tests were not run in that earlier review because Java was not installed. GitHub Actions ran them.
- GitHub Actions "Tests" on `9d4b58e` finished with success (push at 1:27 AM IST, 28 Dec 2026).

Before calling a change done, confirm:

- the database is still opened read-only on every path
- duplicates, missing, pending and conflicts still produce `REVIEW`
- a failed or incomplete final snapshot still produces `REVIEW`
- a planner still cannot drop or add an item
- the remote sandbox still accepts only synthetic or anonymous input
- the optional daily schedule stays off unless a user enables it
- the harness still rejects `--manifest` without `--db`, `--db` without `--manifest`, and `--demo` combined with those paths
- the harness exits 0 only for `VERIFIED`, 1 for `REVIEW` or `BLOCKED`, and 2 for a bad manifest
- a process rubric score of 100 still cannot approve a batch that is not `VERIFIED`
