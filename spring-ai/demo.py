"""Exercise both installed Python MCP servers from the packaged Spring AI client."""
import argparse
import os
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from obg.engine import Engine

JAR = Path(__file__).resolve().parent / "target/commerce-review-0.1.0-exec.jar"
CASES = {
    "matched": "batch=VERIFIED coverage=FRESH active=0 result=NO_FLAGS",
    "wrong_amount": "batch=VERIFIED coverage=FRESH active=1 result=REVIEW",
    "missing_row": "batch=REVIEW coverage=FRESH active=0 result=REVIEW",
    "missing_coverage": "batch=VERIFIED coverage=UNKNOWN active=0 result=REVIEW",
}


def seed(path, case):
    goal = dict(run="checkout", id="p1", state="saved")
    (path / "manifest.json").write_text(json.dumps([goal]), encoding="utf-8")
    with sqlite3.connect(path / "batch.db") as db:
        db.execute("CREATE TABLE outcomes(run TEXT,id TEXT,state TEXT)")
        if case != "missing_row":
            db.execute("INSERT INTO outcomes VALUES (:run,:id,:state)", goal)
    shop = Engine(path / "shop.db")
    now = int(time.time())
    for source, kind, obj, amount in [
        ("payments", "payment.succeeded", "p1", 900 if case == "wrong_amount" else 1200),
        ("orders", "order.created", "o1", 1200),
    ]:
        shop.ingest(dict(id=obj, kind=kind, ref="o1", object_id=obj, source=source,
                         occurred=now-5, amount=amount, currency="USD"), now)
        if case != "missing_coverage":
            shop.ingest(dict(id=source, kind="source.coverage", source=source,
                             ref=source, object_id=source, occurred=now), now)
    shop.scan(now)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", choices=CASES, help="Monitor one synthetic case for five minutes")
    args = parser.parse_args()
    env = dict(os.environ, COMMERCE_PASSES="60" if args.watch else "1")
    if args.watch:
        with tempfile.TemporaryDirectory() as folder:
            seed(Path(folder), args.watch)
            subprocess.run(["java", "-jar", str(JAR)], cwd=folder, env=env, check=True)
    else:
        # Evaluations stay offline even if the operator configured model routes.
        env = {k: v for k, v in env.items() if not k.startswith("BATCHPROOF_AI_")}
        for case, expected in CASES.items():
            with tempfile.TemporaryDirectory() as folder:
                seed(Path(folder), case)
                run = subprocess.run(["java", "-jar", str(JAR)], cwd=folder, env=env,
                                     stdout=subprocess.PIPE, text=True, timeout=75)
                print(case, run.stdout.strip(), flush=True)
                if run.returncode or expected not in run.stdout.splitlines():
                    raise SystemExit(f"{case} expected {expected}")
