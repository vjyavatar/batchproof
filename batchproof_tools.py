"""Host-configured, read-only verification tools. No model calls."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from batchproof import sqlite_snapshot, loads, sqlite_reader, verify


def bind(manifest, database):
    """Freeze approved goals at startup. Open a fresh read-only connection per call."""
    goals = loads(Path(manifest).read_text(encoding="utf8"))
    uri = Path(database).resolve().as_uri() + "?mode=ro"

    def verify_batch() -> str:
        """Check the approved batch. Only VERIFIED allows success. REVIEW requires investigation."""
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                db.execute("SELECT run,id,state FROM outcomes LIMIT 0")
                read = sqlite_reader(db)
                report = verify(goals, read, final_snapshot=sqlite_snapshot(db, read))
            return json.dumps(dict(status=report["status"], total=report["total"],
                                   verified=report["verified"],
                                   issues=dict(Counter(report["review"].values()))))
        except (sqlite3.Error, ValueError):
            return json.dumps({"status": "REVIEW", "error": "check_configuration"})

    return verify_batch


def openai_tool(manifest, database):
    from agents import function_tool
    return function_tool(bind(manifest, database))


def langchain_tool(manifest, database):
    from langchain_core.tools import tool
    return tool(bind(manifest, database))


def crewai_tool(manifest, database):
    from crewai.tools import tool
    return tool("verify_batch")(bind(manifest, database))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    from mcp.server.fastmcp import FastMCP
    server = FastMCP("BatchProof")
    server.add_tool(bind(args.manifest, args.db))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
