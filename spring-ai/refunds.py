"""Replay three synthetic refund cases against the released Java and Python packages."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
from urllib.request import urlopen

from obg.engine import Engine

URL = ("https://repo.maven.apache.org/maven2/io/github/vjyavatar/commerce-review/"
       "0.1.0/commerce-review-0.1.0-exec.jar")
DIGEST = "b648b928a65041a4ef013269f4fb0a80113136f803233be8ce44b2cad425aaba"
CASES = [
    ("A", True, [5000, 8000], []),
    ("B", True, [5000], ["cancelled_paid"]),
    ("C", False, [9000], ["refund_integrity"]),
]


def replay(jar, folder, label, cancelled, totals, rules):
    # Refund updates are cumulative snapshots of a single payment, in cents.
    now = int(time.time())
    engine = Engine(folder / "shop.db")
    events = [("order.created", "o1", 8000), ("payment.succeeded", "p1", 8000)]
    if cancelled:
        events.append(("order.cancelled", "o1", None))
    events.extend(("payment.refunded", "p1", value) for value in totals)
    manifest = []
    for index, (kind, object_id, amount) in enumerate(events):
        event = dict(id=f"event{index}", source="payments" if kind.startswith("payment.") else "orders",
                     ref="o1", object_id=object_id, kind=kind, occurred=now-10+index)
        if amount is not None:
            event.update(amount=amount, currency="USD")
        engine.ingest(event, now)
        manifest.append(dict(run="refunds", id=event["id"], state="saved"))
    for source in ("payments", "orders"):
        engine.ingest(dict(id=source, kind="source.coverage", source=source,
                           ref=source, object_id=source, occurred=now), now)
    observed = sorted(i["rule"] for i in engine.scan(now)["incidents"] if i["state"] != "resolved")
    if observed != rules:
        raise RuntimeError(f"{label} expected {rules}, got {observed}")
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    # Fixture receipt log, independent of any real merchant account.
    with sqlite3.connect(folder / "batch.db") as db:
        db.execute("CREATE TABLE outcomes(run TEXT,id TEXT,state TEXT)")
        db.executemany("INSERT INTO outcomes VALUES (:run,:id,:state)", manifest)
    env = {k: v for k, v in os.environ.items() if not k.startswith("BATCHPROOF_AI_")}
    env["COMMERCE_PASSES"] = "1"
    output = subprocess.check_output(["java", "-jar", str(jar)], cwd=folder,
                                     text=True, env=env, timeout=75)
    verdict = "REVIEW" if rules else "NO_FLAGS"
    expected = f"batch=VERIFIED coverage=FRESH active={len(rules)} result={verdict}"
    if expected not in output.splitlines():
        raise RuntimeError(f"{label} expected {expected}, got {output}")
    print(label, expected, *observed, flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        jar = Path(tmp) / "review.jar"
        with urlopen(URL, timeout=60) as response:
            jar.write_bytes(response.read(32 * 1024 * 1024))
        if sha256(jar.read_bytes()).hexdigest() != DIGEST:
            raise SystemExit("Unexpected Java binary. Stopping before execution.")
        for case in CASES:
            with tempfile.TemporaryDirectory() as folder:
                replay(jar, Path(folder), *case)
