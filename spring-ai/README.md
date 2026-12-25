# Spring AI checkout review

An order costs $12. A payment of $9 was saved exactly once. BatchProof can verify the write, but OpenBusinessGuard still finds the amount mismatch. This small Spring Boot client shows both signals in one line.

## Run all four examples

Use JDK 21, Maven 3.9+, Python 3.12 and Git. In a fresh directory on Linux or macOS, run the following commands. For Windows PowerShell, use `python` in place of `python3` and activate with `.\.venv\Scripts\Activate.ps1`.

```sh
git clone https://github.com/vjyavatar/batchproof.git
git clone https://github.com/vjyavatar/openbusinessguard.git
git -C openbusinessguard checkout fee5c5ce5af6c248a72d0018646f30c1af355a9b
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

## How it works

1. The Python harness creates an approved manifest and two temporary SQLite databases, then runs the business scan.
2. Spring AI starts both installed MCP servers over standard input and output. The Java client requires a single provider for each requested tool and calls only `verify_batch` and `business_status`.
3. Java checks the verified count, both coverage flags and unresolved incidents. It prints aggregate results. Missing tools or malformed responses can stop the run. The harness fails if a result differs from its expectation.
4. The Spring context closes the servers and the harness discards the example data.

NO_FLAGS describes these checks on the supplied snapshots. The client does not match identities across systems, refresh business scans, prove settlement, approve refunds or modify payments. Keep it on synthetic data. The business tool can return detailed records to the local JVM. There are no model calls.

[Java client](src/main/java/ai/celesys/CommerceReview.java) · [Python scenarios](demo.py) · [Continuous integration](https://github.com/vjyavatar/batchproof/actions/workflows/test.yml)
