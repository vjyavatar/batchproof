# BatchProof workflows

The diagrams follow `batchproof.py` (`verify`, `compare`), `batchproof_tools.py`, `hosted/server.py` and `batchproof_agents.py` on `main` at `9e8b71e`, after merging pull requests #1 and #2.

## Verification flow

```mermaid
flowchart TD
  M[Approved manifest: run, id, expected state] --> V{Manifest valid?}
  V -->|No: empty, duplicate ID, pending goal, several runs| E[ValueError: command line exits 2]
  V -->|Yes| Q[Read each unresolved ID from the evidence source]
  DB[(SQLite outcomes, opened read-only)] --> Q
  Q --> C{Compare rows with the goal}
  C -->|One matching row| OK[verified]
  C -->|More than one row| DUP[duplicate]
  C -->|Other ID or run| WS[wrong_scope]
  C -->|Bad row list| INV[invalid]
  C -->|No row| MISS[missing]
  C -->|State is pending| PEND[pending: waiting]
  C -->|Finished field or state disagrees| CON[conflict]
  C -->|Reader error| UNA[unavailable]
  MISS --> R{Rounds left?}
  PEND --> R
  UNA --> R
  R -->|Yes| Q
  R -->|No| REV
  DUP --> REV[Collect review]
  CON --> REV
  WS --> REV
  INV --> REV
  OK --> S{All verified and final snapshot enabled?}
  S -->|No snapshot| VER[VERIFIED]
  S -->|Yes| SNAP[Re-read every ID in one read transaction]
  SNAP -->|All still verified| VER
  SNAP -->|Late duplicate, change, or snapshot failed| REV
  REV --> REVIEW[REVIEW: exit 1 on the command line]
  VER --> APP[Application may report success]
```

## Local and remote MCP

```mermaid
flowchart LR
  subgraph Local[Local: private work]
    A[AI client] -->|stdio| L[batchproof-mcp goals.json --db data.db]
    L --> T1[verify_batch]
    L --> T2[list_agents]
    L --> T3[run_agent_team]
    T1 --> RO[(Your SQLite, read-only)]
    T3 --> AG[Seven runtime agents]
  end
  subgraph Remote[Remote: public sandbox]
    B[AI client] -->|Streamable HTTP| H[batchproof-mcp.onrender.com/mcp]
    H --> S1[batchproof_demo: synthetic 100 sends]
    H --> S2[check_batch_indices: anonymous positions]
    H --> S3[openbusinessguard_demo: synthetic orders]
  end
```

## Seven runtime agents, one bounded cycle

```mermaid
sequenceDiagram
  participant RL as Review lead
  participant BA as Business analyst
  participant GR as Guardrails reviewer
  participant DV as Developer
  participant HE as Harness engineer
  participant QA as QA engineer
  participant EV as Evaluator
  RL->>BA: Plan the check
  BA->>GR: Acceptance criteria
  GR->>GR: Database exists, manifest nonempty, goals valid
  alt Precheck fails
    GR-->>RL: BLOCKED, run stops
  else Precheck passes
    GR->>DV: Valid goals
    DV->>HE: Read-only verify with final snapshot, fix plan
    HE->>QA: Late-duplicate replay in a disposable database
    QA->>EV: Unchanged bytes, totals add up, replay result
    EV->>RL: Rubric score out of 100
    RL->>RL: APPROVE_VERIFIED, REFINE_NEXT_CYCLE, or HOLD_FOR_HUMAN_REVIEW
    RL->>BA: Next cycle only if refining and cycles remain (max 5)
  end
```

The optional daily schedule is on `main` after pull request #1. It stays off unless a user enables it. Installing BatchProof does not start a timer.

## Ecommerce batch completion

OpenBusinessGuard ecommerce rules that are really about whether expected items finished are checked here as ordinary BatchProof batches: fulfilments, split shipments, refunds, returns, chargeback ledger rows, reversals, revised orders and captures. Amount totals, SLA deadlines, live merchant connectors and bank feeds stay outside BatchProof. `batchproof-ecommerce-sim` runs those synthetic batches, including clean controls and incomplete-evidence cases.
