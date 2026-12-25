"""Read-only verification agent for batch tools."""
import argparse
import json
import sqlite3
import time
from pathlib import Path


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def loads(raw):
    return json.loads(raw, object_pairs_hook=unique_object)


def validate(row):
    if type(row) is not dict or not {"id", "run", "state"} <= row.keys():
        raise ValueError("each record requires id, run and state")
    if any(type(row[k]) is not str or not row[k].strip()
           for k in ("id", "run", "state")):
        raise ValueError("id, run and state must be nonempty strings")
    if any(type(k) is not str or type(v) not in (str, int, bool)
           for k, v in row.items()):
        raise ValueError("only string, integer and boolean fields are supported")


def compare(goal, rows):
    if type(rows) is not list:
        return "invalid"
    if not rows:
        return "missing"
    if len(rows) > 1:
        return "duplicate"
    actual = rows[0]
    try:
        validate(actual)
    except ValueError:
        return "invalid"
    if actual["id"] != goal["id"] or actual["run"] != goal["run"]:
        return "wrong_scope"
    if any(type(actual.get(k)) is not type(v) or actual[k] != v
           for k, v in goal.items() if k != "state"):
        return "conflict"
    if actual["state"] == goal["state"]:
        return "verified"
    return "pending" if actual["state"] == "pending" else "conflict"


def verify(goals, read, *, rounds=3, delay=0.1, planner=None, final_snapshot=None):
    """read(run, id) returns all matching rows. planner may reorder retries."""
    if type(goals) is not list or not goals:
        raise ValueError("provide a nonempty manifest")
    if type(rounds) is not int or not 1 <= rounds <= 10 or not 0 <= delay <= 60:
        raise ValueError("invalid polling limits")
    targets = {}
    for goal in goals:
        validate(goal)
        if goal["id"] in targets or goal["state"] == "pending":
            raise ValueError("duplicate id or nonterminal goal")
        targets[goal["id"]] = goal.copy()
    if len({g["run"] for g in targets.values()}) != 1:
        raise ValueError("use one run per manifest")
    goals_run = next(iter(targets.values()))["run"]
    history = {key: [] for key in targets}
    queue = list(targets)
    fallbacks = 0
    poll_reads = 0
    for step in range(rounds):
        if step:
            if planner and len(queue) > 1:
                try:
                    order = planner({k: history[k][-1] for k in queue})
                    if type(order) is not list or sorted(order) != sorted(queue):
                        raise ValueError("planner changed scope")
                    queue = order.copy()
                except Exception:
                    fallbacks += 1
            time.sleep(delay * 2 ** min(step - 1, 3))
        poll_reads += len(queue)
        retry = []
        for key in queue:
            goal = targets[key]
            try:
                result = compare(goal, read(goal["run"], key))
            except Exception:
                result = "unavailable"
            history[key].append(result)
            if result in {"missing", "pending", "unavailable"}:
                retry.append(key)
        queue = retry
        if not queue:
            break
    snapshot_state = "disabled" if final_snapshot is None else "skipped"
    snapshot_checked = 0
    # Never allow a second look to erase a known conflict.
    if final_snapshot is not None and all(h[-1] == "verified" for h in history.values()):
        try:
            snapshot = final_snapshot(goals_run, tuple(targets))
            if type(snapshot) is not dict or set(snapshot) != set(targets):
                raise ValueError("incomplete final snapshot")
            results = {key: compare(goal, snapshot[key]) for key, goal in targets.items()}
        except Exception:
            snapshot_state = "unavailable"
            results = dict.fromkeys(targets, "unavailable")
        else:
            snapshot_checked = len(results)
            snapshot_state = "verified" if all(r == "verified" for r in results.values()) else "review"
        for key, result in results.items():
            history[key].append(result)
    review = {k: h[-1] for k, h in history.items() if h[-1] != "verified"}
    return dict(status="REVIEW" if review else "VERIFIED",
                total=len(targets), verified=len(targets)-len(review),
                review=review, history=history, planner_fallbacks=fallbacks,
                metrics=dict(poll_rounds=step + 1, poll_reads=poll_reads,
                             retry_reads=poll_reads - len(targets),
                             final_snapshot=snapshot_state,
                             snapshot_checked=snapshot_checked))


def sqlite_snapshot(db, read):
    """Create a point-in-time checker on a dedicated SQLite connection."""
    def snapshot(run, ids):
        if db.in_transaction:
            raise ValueError("snapshot requires a fresh transaction")
        db.execute("BEGIN")
        try:
            return {key: read(run, key) for key in ids}
        finally:
            db.execute("ROLLBACK")
    return snapshot


def sqlite_reader(db):
    def read(run, key):
        rows = db.execute("SELECT * FROM outcomes WHERE run=? AND id=? LIMIT 2",
                          (run, key))
        names = [col[0] for col in rows.description]
        return [dict(zip(names, row)) for row in rows]
    return read


def demo():
    goals = [dict(run="demo", id=str(i), state="sent") for i in range(1, 101)]
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
        db.executemany("INSERT INTO outcomes VALUES (:run,:id,:state)",
                       goals[:97] + [goals[96], dict(goals[97], state="failed"),
                                     dict(goals[98], state="pending")])
        return verify(goals, sqlite_reader(db), delay=0)


def local_planner(model):
    """Ask a local Ollama model to prioritize opaque indices only."""
    from urllib.request import ProxyHandler, build_opener, Request, HTTPRedirectHandler

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    opener = build_opener(ProxyHandler({}), NoRedirect())

    def plan(pending):
        keys = list(pending)
        prompt = ("Order retry indices by likelihood of quick resolution. "
                  "Return only JSON with key order and every zero-based index "
                  "exactly once. Observations: " + json.dumps(list(pending.values())))
        body = json.dumps(dict(model=model, prompt=prompt, stream=False,
                               format="json")).encode()
        request = Request("http://127.0.0.1:11434/api/generate", body,
                          {"Content-Type": "application/json"})
        with opener.open(request, timeout=10) as response:
            order = loads(loads(response.read(65536))["response"])["order"]
        if (type(order) is not list or any(type(i) is not int for i in order)
                or sorted(order) != list(range(len(keys)))):
            raise ValueError("invalid priority list")
        return [keys[i] for i in order]
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", nargs="?")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--db", help="SQLite outcomes database")
    parser.add_argument("--model", help="optional local Ollama model for database retries")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    try:
        if args.demo and not (args.manifest or args.db or args.model):
            report = demo()
        elif args.manifest and args.db and not args.demo:
            goals = loads(Path(args.manifest).read_text(encoding="utf8"))
            db = sqlite3.connect(Path(args.db).resolve().as_uri()+"?mode=ro", uri=True)
            try:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                read = sqlite_reader(db)
                report = verify(goals, read, rounds=args.rounds,
                                final_snapshot=sqlite_snapshot(db, read),
                                planner=local_planner(args.model) if args.model else None)
            finally:
                db.close()
        else:
            parser.error("choose --demo or MANIFEST --db FILE")
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return int(report["status"] != "VERIFIED")


if __name__ == "__main__":
    raise SystemExit(main())
