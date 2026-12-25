"""Prove a changed synthetic write reaches a real Chromium tab via Java and MCP."""
import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from demo import seed, JAR

env = {k: v for k, v in os.environ.items() if not k.startswith("BATCHPROOF_AI_")}
env.update(COMMERCE_PASSES="4", COMMERCE_PORT="0")
with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
    folder = Path(directory)
    seed(folder, "missing_row")
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 390, "height": 820})
    with subprocess.Popen(["java", "-jar", str(JAR)], cwd=folder, env=env,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            url = next(s.split()[1] for s in proc.stdout if s.startswith("Monitor http://127.0.0.1:"))
            page.goto(url)
            expect(page.locator("#master")).to_have_text("REVIEW", timeout=20000)
            with sqlite3.connect(folder / "batch.db") as db:
                db.execute("INSERT INTO outcomes VALUES ('checkout','p1','saved')")
            expect(page.locator("#master")).to_have_text("NO FLAGS", timeout=18000)
            expect(page.locator("#reporting")).to_have_text("4 / 4")
            expect(page.locator("#rows")).to_contain_text("REVIEW")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            print("Monitor observed REVIEW then NO FLAGS after synthetic write")
        finally:
            proc.terminate()
            browser.close()
