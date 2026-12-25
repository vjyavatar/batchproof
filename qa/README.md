# Offline commerce evaluations

Run from the BatchProof repository with Python 3.12, the hosted MCP SDK version
and the matching OpenBusinessGuard checkout next to this checkout.

```sh
python -m pip install mcp==1.29.0
PYTHONPATH=../openbusinessguard python -m unittest discover -s qa -v
```

This command uses synthetic records and disposable SQLite databases. Configure
PYTHONPATH to point to the intended OpenBusinessGuard source tree. Both
checkouts must include the final snapshot and changed evidence review updates.

* Compare the executable fixture set with the rule catalog. Adding a rule
  requires an example.
* For 83 operational rules, trigger a discrepancy, supply an incomplete
  correction and require that the case stay open, then supply complete
  corrected evidence and require resolution.
* Exercise eight order and refund rules before and after coverage markers.
  Evaluate nine payout and bank rules in separate databases and compare
  with a clean settlement.
* Distinguish delivery replay, duplicate captures, changed review evidence
  and a read-only import check. Verify that a final snapshot catches a late
  duplicate and an amount that changed after its first read.
* Inspect the public MCP tool list and invoke the SDK locally with synthetic
  examples. Check output flags, invalid input rejection and socket connections.

## Limits

These checks cover detection examples, not field accuracy. They do not estimate
false-positive rates. The 17 commerce, refund and settlement examples lack the
full three-stage correction matrix used for operations. Run the upstream
suites separately for additional coverage. A snapshot cannot prevent later
writes. Provider credentials, live webhooks, cross-tenant isolation, throughput,
external MCP transport and authorization are outside this harness.
