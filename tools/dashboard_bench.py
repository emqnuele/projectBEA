"""How long the dashboard keeps a person waiting, in a real browser.

Starts the real `bea --web` over the data of an install somebody has used for months, opens
it in Chromium and clicks through it, on this machine and over a slower link. A page counts
as there when what it is about is drawn (a name, an objective, a switch), not when its
skeleton is. No key, no network.

    npm run build --prefix src/web/frontend
    uv run python tools/dashboard_bench.py                          # this checkout
    uv run python tools/dashboard_bench.py --root ../old            # another one, built, same machine
    uv run python tools/dashboard_bench.py --json after.json

It needs node and Playwright (`npm i -g playwright && npx playwright install chromium`).
"""

import argparse
import json
import os
import random
import shutil
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.app_bench import Engine, Model, make_home  # noqa: E402

BROWSE = Path(__file__).with_name("dashboard_bench.mjs")

# what somebody who has had her for half a year holds
CONVERSATIONS = 300
LINES = 80
PEOPLE = 120
MET = 500
WORDS = ("ciao dragon stream night coffee music build creeper laugh story quiet "
         "forest signal river window tomorrow friend castle orbit lantern").split()

# the answers a screen waits for, asked straight to the engine
ANSWERS = ("/status", "/overview", "/config", "/settings", "/days", "/memory/people",
           "/memory/roster?limit=500", "/usage?hours=720", "/voices")


def _said(rng: random.Random, words: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(words))


def furnish(home: Path) -> None:
    """Months of use, written the way she writes them. The database exists already."""
    rng = random.Random(7)
    now = time.time()
    talks = home / "data" / "conversations"
    talks.mkdir(parents=True, exist_ok=True)
    for i in range(CONVERSATIONS):
        start = datetime.now() - timedelta(hours=13 * (i + 1))
        name = start.strftime("%Y%m%d_%H%M%S")
        messages = [{"role": "user" if n % 2 == 0 else "assistant", "content": _said(rng, 18),
                     "timestamp": (start + timedelta(seconds=20 * n)).isoformat()} for n in range(LINES)]
        (talks / f"{name}.json").write_text(json.dumps(
            {"session_id": name, "start_time": start.isoformat(), "title": f"Evening {i}",
             "messages": messages}, indent=2), encoding="utf-8")

    db = sqlite3.connect(home / "data" / "bea.db")
    with db:
        for i in range(PEOPLE):
            at = now - i * 3600
            db.execute("INSERT INTO people (person_id, primary_name, attitude, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?)", (f"p{i}", f"Person {i}", _said(rng, 8), at, at))
            db.executemany("INSERT INTO facts (person_id, text, created_at) VALUES (?, ?, ?)",
                           [(f"p{i}", f"{n} {_said(rng, 12)}", at) for n in range(12)])
        for i in range(MET):
            who, at = f"twitch:{i}", now - i * 900
            db.execute("INSERT INTO identities VALUES (?, ?, 'twitch', ?, ?, ?, ?)",
                       (who, f"p{i}" if i < PEOPLE else None, str(i), f"Viewer {i}", at - 9e5, at))
            db.execute("INSERT INTO roster (identity, message_count, promoted) VALUES (?, ?, ?)",
                       (who, rng.randrange(1, 900), int(i < PEOPLE)))
            db.executemany("INSERT INTO roster_sessions VALUES (?, ?)", [(who, f"s{n}") for n in range(4)])
        db.executemany("INSERT INTO messages (conversation_key, surface, session_id, role, content, ts) "
                       "VALUES ('dashboard:owner', 'chat:ui', 's', ?, ?, ?)",
                       [("user" if n % 2 else "bea", _said(rng, 18) if n < 59 else "Last word", now - 60 + n)
                        for n in range(60)])
        for i in range(8):
            db.execute("INSERT INTO objectives (text, position, created_at, updated_at) VALUES (?, ?, ?, ?)",
                       (f"Objective {i}", i, now, now))
        for hour in range(24 * 30):
            for purpose in ("mind", "dream", "memory"):
                db.execute("INSERT INTO token_usage (hour, purpose, model, calls, prompt_tokens, "
                           "completion_tokens, cost, priced_calls) VALUES (?, ?, 'scripted', 9, ?, ?, 0.01, 9)",
                           (int(now // 3600 - hour) * 3600, purpose,
                            rng.randrange(10_000, 90_000), rng.randrange(500, 4000)))
        for i in range(12):
            at = now - 86_400 * (i + 1)
            dream = db.execute("INSERT INTO dreams (started_at, ended_at, trigger, status) "
                               "VALUES (?, ?, 'manual', 'done')", (at, at + 300)).lastrowid
            db.executemany("INSERT INTO dream_steps (dream_id, at, kind, line) VALUES (?, ?, 'thought', ?)",
                           [(dream, at + n, _said(rng, 14)) for n in range(20)])
    db.close()


def answers(engine: Engine) -> Dict[str, Dict[str, float]]:
    """Milliseconds and bytes of what the screens ask for, without a browser."""
    out = {}
    for path in ANSWERS:
        took, size = [], 0
        for _ in range(12):
            started = time.perf_counter()
            status, _headers, data = engine.ask("GET", path)
            took.append(1000 * (time.perf_counter() - started))
            if status != 200:
                raise RuntimeError(f"{path} said {status}")
            size = len(data)
        out[path] = {"ms": round(statistics.median(took), 1), "bytes": size}
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="the checkout to measure, with its dashboard built")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--idle", type=int, default=15, help="seconds of looking at the overview")
    parser.add_argument("--link", default="", help="only this one: `this machine`, `remote` or `phone`")
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    root = args.root.resolve()
    if not (root / "src/web/frontend/dist/index.html").is_file():
        parser.error(f"no dashboard built in {root}: npm run build --prefix src/web/frontend")

    os.environ["PYTHONPATH"] = str(root)
    bea: List[str] = [sys.executable, "-m", "src.cli"]
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    home = make_home("light", model.server_port, Path("nowhere"))
    try:
        # the first start makes the database the rest is written in
        first = Engine(bea, home)
        try:
            first.answers()
            first.settled()
        finally:
            first.stop()
        furnish(home)

        engine = Engine(bea, home)
        try:
            engine.answers()
            engine.settled()
            engine.sign_in()
            results: Dict[str, Any] = {"answers": answers(engine)}
            done = subprocess.run(
                ["node", str(BROWSE), f"http://127.0.0.1:{engine.port}", engine.cookie,
                 str(args.rounds), str(args.idle), args.link], stdout=subprocess.PIPE, text=True, check=True)
            results.update(json.loads(done.stdout))
        finally:
            engine.stop()
    finally:
        shutil.rmtree(home, ignore_errors=True)

    for part, rows in results.items():
        print(f"\n{part}")
        for name, row in rows.items():
            print(f"  {name:<28}" + "  ".join(f"{k} {v:>9}" for k, v in row.items()))
    if args.json:
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
