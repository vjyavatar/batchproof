# Spring AI checkout review

An order costs $12. A payment of $9 was saved exactly once. BatchProof can verify the write, but OpenBusinessGuard still finds the amount mismatch. This small Spring Boot client shows both signals in one line.

## Run all four examples

Use JDK 21, Maven 3.9+, Python 3.12 and Git. In a fresh directory on Linux or macOS, run the following commands. For Windows PowerShell, use `python` in place of `python3` and activate with `.\.venv\Scripts\Activate.ps1`.

```sh
git clone https://github.com/vjyavatar/batchproof.git
git clone https://github.com/vjyavatar/openbusinessguard.git
git -C openbusinessguard checkout b765ba079072e3f0e7774fce9377fee163b92626
python3 -m venv .venv
. .venv/bin/activate
python -m pip install './batchproof[mcp]' ./openbusinessguard
cd batchproof
mvn -B -ntp -f spring-ai/pom.xml package
python spring-ai/demo.py
```

The first build downloads dependencies. No model key, merchant account or hosted service is required. Use the launcher so the servers work inside disposable directories with synthetic records.

| Example | BatchProof | Business evidence | Combined signal |
|---|---|---|---|
| matched | Verified | No open incident, fresh coverage | NO_FLAGS |
| wrong_amount | Verified | One active incident | REVIEW |
| missing_row | Review | No open incident | REVIEW |
| missing_coverage | Verified | Coverage unknown | REVIEW |

## Live monitor

After building, run the following from the repository root.

```sh
python spring-ai/demo.py --watch wrong_amount
```

Open [the local monitor](http://127.0.0.1:8766/) while the process runs. Choose any case name from the table. Set `COMMERCE_PORT` to change the port. The page polls once a second and keeps the last 150 events in memory. The master repeats the checks 60 times, waiting five seconds between passes. Stop with Ctrl+C. Each pass rereads the batch and existing business snapshot. Coverage can expire. The example does not connect to a live shop.

The Java master coordinates two evidence specialists, a deterministic guardrail check and an optional advisor. A failed business tool has active count -1 (unknown). No model may change a decision. [Configure primary and fallback models](GATEWAY.md) to enable hints during monitoring. Reservations apply across a single Java process. Restarting resets the budget. Actual charges depend on provider pricing.

[The dashboard test](check_monitor.py) starts Java, changes a temporary SQLite record and checks that Chromium observes the transition from REVIEW to NO FLAGS.

## Use Java and Python together

The Python servers are also installable with `python -m pip install 'batchproof[mcp]==0.3.2' openbusinessguard==0.8.1`. To build a local Maven dependency run `mvn -f spring-ai/pom.xml clean install`. This installs `io.github.vjyavatar:commerce-review:0.1.0` in your own Maven cache. Import `ai.celesys.ReviewMaster` with two read-only tool callbacks, a ModelGateway and an event consumer. The executable has classifier `exec`. See [Central publishing and verification](PUBLISH.md) for remote availability checks.

## How it works

1. The Python harness creates an approved manifest and two temporary SQLite databases, then runs the business scan.
2. Spring AI starts both installed MCP servers over standard input and output. The Java client requires a single provider for each requested tool and calls only `verify_batch` and `business_status`.
3. Java checks the verified count, both coverage flags and unresolved incidents. It prints aggregate results. A failed specialist triggers review. Failure to start an MCP server can stop startup. The harness fails if a result differs from its expectation.
4. The Spring context closes the servers and the harness discards the example data.

NO_FLAGS describes these checks on the supplied snapshots. The client does not match identities across systems, refresh business scans, prove settlement, approve refunds or modify payments. Keep it on synthetic data. The business tool can return detailed records to the local JVM. The default evaluation makes no model calls.

[Java client](src/main/java/ai/celesys/CommerceReview.java) · [Python scenarios](demo.py) · [Continuous integration](https://github.com/vjyavatar/batchproof/actions/workflows/test.yml)

## Refund challenge

[Predict the three decisions](https://batchproof.celesys.ai/refunds/) and then run this from the repository root in a fresh virtual environment with Java 21 and Python 3.12.

```sh
python -m pip install "batchproof[mcp]==0.3.2" openbusinessguard==0.8.1
python spring-ai/refunds.py
```

The script fetches the [published Maven executable](https://repo.maven.apache.org/maven2/io/github/vjyavatar/commerce-review/0.1.0/) and checks its SHA-256 before launching it. Each case uses a temporary receipt log and an independent synthetic business event store. It exits with an error if any decision or rule differs. A real integration must supply independent records and coverage.

For a single $80 capture, case A has cumulative refunds of $50 then $80 on a cancelled order (NO_FLAGS), B has just $50 on a cancelled order (REVIEW, cancelled_paid), and C has $90 on an active order (REVIEW, refund_integrity). All three have complete receipt logs. Review requires human investigation.
