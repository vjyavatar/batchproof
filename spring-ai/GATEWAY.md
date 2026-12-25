# Optional Java model advice

The default gateway makes no model calls. The program computes its own decision first. A model receives only the fixed instructions and either `REVIEW` or `NO_FLAGS`. It cannot change the result, approve recovery or execute tools. The model name and optional route credential are sent to that route. Never embed customer data in model names.

## Local example

Set these variables before starting the Java process. Replace the fixture model names with models already served by your own OpenAI-compatible chat endpoint. Omit **all** fallback settings for just one model.

```sh
export BATCHPROOF_AI_BUDGET_MICROS=0
export BATCHPROOF_AI_PRIMARY_URL=http://127.0.0.1:11434/v1/chat/completions
export BATCHPROOF_AI_PRIMARY_MODEL=local-model
export BATCHPROOF_AI_PRIMARY_RESERVE_MICROS=0
export BATCHPROOF_AI_FALLBACK_URL=http://127.0.0.1:11434/v1/chat/completions
export BATCHPROOF_AI_FALLBACK_MODEL=second-local-model
export BATCHPROOF_AI_FALLBACK_RESERVE_MICROS=0
```

## Paid or remote routes

Use a trusted HTTPS endpoint ending in `/chat/completions`. Plain HTTP and zero-cost reservations are available only for literal loopback addresses `127.0.0.1` and `[::1]`. URL credentials, queries, fragments and redirects are disallowed. If required, inject a separate bearer token through `BATCHPROOF_AI_PRIMARY_KEY` or `BATCHPROOF_AI_FALLBACK_KEY` using your own secret manager. There is no automatic lookup of provider credentials.

One gateway instance shares a cumulative budget across the whole monitoring run (up to 60 passes), in integer millionths of a US dollar. Calls are serialized. Keep the same instance across passes. A new instance starts a fresh budget. Set each reservation conservatively to an upper bound for one request including prompt, output, provider fees, rounding and any minimum charges. For example a budget of 10,000 micros ($0.01) allows a 7,000-micro attempt followed by a 3,000-micro attempt. An unaffordable route is skipped. A timeout, malformed response or failed attempt consumes its full reservation. A successful primary stops routing. Each configured route is tried at most once per pass. Reservations are accounting estimates. They cannot enforce actual vendor billing or cap multiple runs. Configure spending controls with the provider.

Requests set `max_tokens=16` and disable streaming. Each attempt has a four-second response deadline, a two-second connection limit and a 16 KiB response body cap. A compatible response contains one choice with an exact advisory code in `message.content`. For `REVIEW`, only `CHECK_EVIDENCE` and `CHECK_COVERAGE` are accepted. For `NO_FLAGS`, only `MONITOR` is accepted.

The result includes `status`, `hint`, `attempts` and `reservedMicros`. Attempts and reserved micros describe that pass only. Sum them to see the run total. Only `ADVISORY` supplies a model hint. Other statuses return `NONE`: `DISABLED`, `INVALID_CONFIG`, `INVALID_SIGNAL`, `BUDGET_LIMIT`, `UNAVAILABLE` or `INTERRUPTED`. Model text and provider exceptions are never returned. Tests use synthetic loopback servers with no external credentials.
