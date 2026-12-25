# Business dashboard

Open index.html locally. It is driven by dashboard_data.json, which was built from the recorded tau-bench retail runs:

- traces/batchproof-f9fd9dc3e426.json
- traces/openbusinessguard-9f4a0587889e.json

Those traces are the 20-order recorded runs. The daily token-usage section uses a separate measured combined run on 1,000 tau-bench retail orders: BatchProof 4 gateway calls, 1 cache hit, 3 cache misses, 91 estimated input tokens, 31 estimated output tokens, cost $0; OpenBusinessGuard 4 calls, 2 hits, 94 estimated input tokens, 42 estimated output tokens, cost $0; 258 estimated tokens together. The counts are character estimates, `max(1, (len(text)+3)//4)`, on the deterministic route, not model-reported paid-model usage.

The daily schedule is optional and off unless a user turns it on with `batchproof-harness --enable-daily-schedule`. Installing BatchProof does not start a background service.

The same dashboard is stored in OpenBusinessGuard at docs/dashboard/.
