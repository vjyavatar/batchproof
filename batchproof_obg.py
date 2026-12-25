"""Verify persisted OpenBusinessGuard monetary events without replaying them."""
import argparse
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from batchproof import sqlite_snapshot, loads, verify

SOURCES = {"payment.succeeded": "payments", "payment.refunded": "payments",
           "order.created": "orders"}
COLUMNS = ("id", "kind", "source", "ref", "object_id", "amount", "currency", "occurred")


def target(event):
    if type(event) is not dict or set(event) != set(COLUMNS):
        raise ValueError("expected exactly " + ", ".join(COLUMNS))
    for field in ("id", "ref", "object_id"):
        if type(event[field]) is not str or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", event[field]):
            raise ValueError("invalid identifier")
    kind = event["kind"]
    if type(kind) is not str or kind not in SOURCES or SOURCES[kind] != event["source"]:
        raise ValueError("unsupported kind or source")
    if type(event["currency"]) is not str or not re.fullmatch("[A-Z]{3}", event["currency"]):
        raise ValueError("invalid currency")
    if type(event["amount"]) is not int or not 0 <= event["amount"] <= 10**12:
        raise ValueError("expected nonnegative integer minor units")
    if type(event["occurred"]) is not int or event["occurred"] < 0:
        raise ValueError("invalid timestamp")
    return dict(event, run="obg-events", state="stored")


def check(events, database, *, rounds=3):
    if type(events) is not list:
        raise ValueError("expected a JSON array")
    goals = [target(event) for event in events]
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        query = "SELECT " + ",".join(COLUMNS) + " FROM events WHERE id=? LIMIT 2"
        db.execute(query, (None,))

        def read(_, key):
            return [dict(row, run="obg-events", state="stored")
                    for row in db.execute(query, (key,))]

        report = verify(goals, read, rounds=rounds, final_snapshot=sqlite_snapshot(db, read))
        report["scope"] = "obg_event_persistence"
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--db", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    try:
        events = loads(Path(args.manifest).read_text(encoding="utf8"))
        report = check(events, args.db, rounds=args.rounds)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return int(report["status"] != "VERIFIED")


if __name__ == "__main__":
    raise SystemExit(main())
