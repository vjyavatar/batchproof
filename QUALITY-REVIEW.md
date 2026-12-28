# BatchProof quality review

Quality review originally run against `main` at `9d4b58e` (release v0.3.2). Pull requests #1 and #2 were later merged. `DESIGN.md` and `docs/workflow.md` are now in the repository. The findings below keep the original evidence and note what changed after those merges.

## What the reference repositories suggest

- **awesome-design-md**: keep one plain DESIGN.md that an agent reads before editing, ending with do's, don'ts and known gaps. Published here as `DESIGN.md`.
- **system-design-primer** and **system-design-101**: start from inputs, outputs and constraints, then show the main parts and the trade-offs in simple visuals. Used for the entry-point and local-versus-remote tables.
- **mermaid**: write the workflow as text diagrams that live next to the code. Published here as `docs/workflow.md`. All three diagrams render with Mermaid 11.
- **superpowers**: evidence before claims (verification-before-completion), and a failing test before a fix (test-driven-development). Each gap below was reproduced by running the command, and each suggested fix names the test that should fail first.
- **ECC**: judge agents by measured results, keep tool inputs narrow and outputs in a fixed shape, give every error path a clear stop, and do not let the same assumptions write and review the code (agent-eval, agent-harness-construction, ai-regression-testing).

The other listed repositories (build-your-own-x, awesome, awesome-python, opencode, claude-code, archify, hyperframes, manim, n8n, dify, airflow, deepseek-harness, hermes-agent, orca, spring-ai) were treated as general quality references. No code was copied from any of them.

## Test results on `9d4b58e`

Run locally on Python 3.13.5 and Node 24.24.0.

| Command | Result |
| --- | --- |
| `python -m unittest -v` | 19 tests, OK, 1 skipped (`test_real_ingestion`, OpenBusinessGuard not on the path) |
| Same, with OpenBusinessGuard v0.8.1 (`b765ba0`) on `PYTHONPATH` | 19 tests, OK, none skipped |
| `npm test` | 4 passed, 0 failed |
| `PYTHONPATH=<obg> python -m unittest discover -s qa -v` (with mcp 1.29.0) | 7 tests, OK |
| `check_adapter.py mcp` (installed package) | Passed: REVIEW, 96 of 100 verified |
| Spring AI Java tests | Not run: Java is not installed here |

GitHub Actions "Tests" on `9d4b58e` finished with success (push at 1:27 AM IST, 28 Dec 2026).

After merging pull requests #1 and #2, `main` at `9e8b71e` ran `python -m unittest -v` as 28 tests, OK, 1 skipped, and `npm test` as 4 passed.

## What is already solid

- The core comparison in `batchproof.py` is deterministic and well covered: duplicates, missing, pending, conflicts, scope errors, invalid reads, planner scope changes, and the final snapshot all have tests.
- SQLite is opened read-only with `mode=ro`, `query_only` and `trusted_schema=OFF` on the command line, the bound tools, the OpenBusinessGuard check and the Developer agent.
- The bound tool freezes the manifest at startup and takes no arguments (`test_tools.py`).
- The public sandbox marks its tools read-only and limits input sizes (`hosted/server.py`), and `hosted/smoke.py` checks 11 cases.
- CI runs on Python 3.10, 3.12 and 3.13, plus adapters, JavaScript, commerce and Spring AI jobs.

## Gaps found in current code and tests

### 1. Harness accepts incomplete or ignored inputs (fixed by merged PR #2)

On `9d4b58e`, `batchproof_harness.py` line 53, and the final `return 0` at line 78:

- `batchproof-harness --db ok.db` printed `{}` and exited 0.
- `batchproof-harness --manifest goals.json` printed `{}` and exited 0.
- `batchproof-harness --demo --manifest goals.json` silently ran the demo.

Pull request #2 (`fix/harness-input-pair`) fixed this and added a test. It is now merged. The harness rejects `--manifest` without `--db`, `--db` without `--manifest`, and `--demo` combined with those paths.

Rechecked on `main` at `6a1ed7d` (release v0.3.3). Gaps 2 through 8 were still present. Gap 1 remained fixed. The follow-up change on this branch addresses gaps 2 through 8 in product code and tests.

### 2. Harness exit code is always 0 when a run happens

`batchproof_harness.py` `main` returns 0 at the end, whatever the verdict. The `batchproof` command line uses 0 for verified, 1 for review and 2 for input error (README, "SQLite and CI").

- `batchproof-harness --demo` ends with `REVIEW` (16 of 20 verified) and exits 0.
- A missing database ends with `BLOCKED` and exits 0.
- A database with no `outcomes` table ends with `REVIEW` (`unavailable`) and exits 0.

A script that trusts the harness exit code would treat these as success. Suggested test first: assert a nonzero exit for REVIEW and BLOCKED.

### 3. Some bad manifests crash the harness with a traceback

The Guardrails reviewer checks row shape, but not duplicate IDs, a `pending` goal, or more than one run (`batchproof_agents.py`, `GuardrailsReviewerAgent.execute`). Those pass the precheck, and then `verify` raises `ValueError` inside the Developer agent, which nothing catches.

- Duplicate ID in the manifest: traceback `ValueError: duplicate id or nonterminal goal`, exit 1.
- Goal with state `pending`: same traceback, exit 1.
- Two runs in one manifest: traceback `ValueError: use one run per manifest`, exit 1.
- Manifest that is not JSON: traceback `JSONDecodeError`, exit 1.

The `batchproof` command line reports the same manifest problems cleanly with exit 2. Suggested fix: have the precheck apply the same manifest rules as `verify` and return `BLOCKED`, or catch the error and return a structured result.

### 4. Guardrails report read-only settings that were never checked

In `GuardrailsReviewerAgent.execute`, `read_only_mode_required`, `query_only_pragma` and `trusted_schema_off` are set to `True` as constants. The precheck never opens the database. The Developer agent does open it read-only, so the run itself is safe, but the trace shows these three checks as if they were measured.

### 5. The QA byte check can miss writes in WAL mode

`QAEngineerAgent.execute` compares `Path(db_path).read_bytes()` before and after. `BatchProofAgentOrchestrator.run` records the "before" bytes the same way. In SQLite WAL mode, a committed write can land in the `-wal` file and leave the main file unchanged. Checked locally: after switching a database to WAL and inserting a row, the main file bytes were identical and the `-wal` file held 16,512 bytes. So `read_only_byte_identical` could report true after a write. The agents open the database read-only, so this is a weak check rather than a known write. A stronger check would compare a content hash of the table, or include the `-wal` file.

### 6. Rubric score of 100 does not mean the batch passed

On a database with no `outcomes` table, the Evaluator returned `rubric_score: 100` while the verdict was `REVIEW`, 0 of 1 verified, `unavailable`. The rubric scores the process checks, not the batch result. The architecture page already says the score is a checklist, but a reader of the trace alone could misread 100.

### 7. Business analyst leaves `pending` out of its zero-tolerance list

`BusinessAnalystAgent.execute` lists `duplicate, conflict, missing, wrong_scope, invalid, unavailable` as `zero_tolerance_issues`. `pending` is missing, even though a pending item keeps the result at `REVIEW`. This is a labeling gap in the trace, not a change in the verdict.

### 8. Agent tests are thin

`test_agents_and_concepts.py` originally had 3 tests. They cover one happy path with a duplicate and a pending item, the gateway, and the demo plus evaluation. There is no test for `BLOCKED`, harness exit codes, bad manifests through the team, or the WAL case. `batchproof_eval.py` has 2 built-in cases. After the merges, that file also has `test_harness_rejects_incomplete_or_ignored_inputs`, and `test_schedule.py` covers the optional daily schedule.

### 9. Design document and workflow diagrams

The original review found that `main` had no DESIGN.md, and that `docs/architecture/batchproof/index.html` explained the seven agents as a step list with no Mermaid diagram. `DESIGN.md` and `docs/workflow.md` are now in the repository.

## Repository state at this check

Original review state on `9d4b58e`:

- `main`: `9d4b58e`, "Add RecallFerry and Signetrail to the app directory and separate npm and GitHub download snapshots", 1:27 AM IST, 28 Dec 2026.
- Open pull request #1: "Add optional daily agent schedule and dashboard token usage" (`cursor/optional-daily-schedule-9d3c`). Checks passed. Not merged at review time.
- Open pull request #2: "Reject incomplete or ignored BatchProof harness inputs" (`fix/harness-input-pair`). Checks passed. Not merged at review time.
- Branch `spring-ai-commerce-demo`: older demo already replaced on `main`. Left unmerged.
- Latest release at review time: v0.3.2.

After the requested merges:

- Pull request #1 merged as `9e8b7e5`.
- Pull request #2 merged as `9e8b71e`.
- `spring-ai-commerce-demo` and `commerce-review-010` were left unmerged.

## Publication

- The quality pack (`DESIGN.md`, `docs/workflow.md`, `QUALITY-REVIEW.md`) is published through a pull request.
- Pull requests #1 and #2 were merged after the original review.
- Remaining gaps 2 through 8 were not fixed in this publication.

## Recheck on v0.3.3

On `6a1ed7d`, gaps 2 through 8 still reproduced: harness exit 0 on REVIEW and BLOCKED, bad manifests raised tracebacks, guardrails hard-coded read-only checks, WAL writes could leave the main file unchanged, rubric 100 accompanied REVIEW, `pending` was missing from the zero-tolerance list, and agent tests were thin. Those findings are the starting list for the follow-up product change.

The follow-up change on this branch fixes gaps 2 through 8 in product code and tests. A later QA loop also found that a waiting `pending` row with unfinished fields was reported as `conflict` and was not retried. Pending now wins over field mismatch, matching the observation table in `DESIGN.md`.
