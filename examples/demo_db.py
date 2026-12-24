"""Create new synthetic demo files in an empty directory."""
import json
from pathlib import Path
import sqlite3

goals = [dict(run="sample", id=str(n), state="sent") for n in range(1, 101)]
with Path("goals.json").open("x") as f:
    json.dump(goals, f)
Path("demo.db").touch(exist_ok=False)
with sqlite3.connect("demo.db") as db:
    db.execute("create table outcomes(run text, id text, state text)")
    db.executemany("insert into outcomes values (:run,:id,:state)",
                   goals[:97]+[goals[96], dict(goals[97], state="failed"),
                               dict(goals[98], state="pending")])
