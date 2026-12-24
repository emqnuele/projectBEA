"""What the whole engine costs, started the way a person starts it.

`tools/bench.py` times one function at a time; this one starts the real `bea --web` in a
throwaway folder, with a scripted model on localhost, and measures from outside: how long
until the dashboard answers, what the process holds, what it burns doing nothing, and what
a typed line costs on top of the model's own time. No key, no network.

    uv run python tools/app_bench.py                              # light and local, 5 starts each
    uv run python tools/app_bench.py --profile local --models data/models
    uv run python tools/app_bench.py --bea ../old/.venv/bin/bea   # another checkout, same machine
    uv run python tools/app_bench.py --json after.json
"""

import argparse
import http.client
import json
import os
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]

# a fresh install speaks through Edge, which is the network: it is started and never talked to
SILENT = frozenset({"light"})

# what the scripted model takes before its first token, and between two of them
FIRST_TOKEN_S = 0.05
TOKEN_S = 0.002
ANSWER = "Ma certo, eccomi qui. Oggi si parla di draghi, poi vediamo cosa succede."

HEADERS = {"X-Bea-Request": "1", "Content-Type": "application/json"}
OWNER = {"BEA_OWNER_USERNAME": "bench", "BEA_OWNER_PASSWORD": "a long bench passphrase 42"}

# what each start turns on. `light` is a fresh install, `hosted` speaks through a server on
# localhost, `local` has every model on this machine
PROFILES: Dict[str, Dict[str, Any]] = {
    "light": {},
    "hosted": {"tts_provider": "openai_compat"},
    "local": {"tts_provider": "kokoro", "stt_provider": "parakeet",
              "hearing": {"vocabulary": [], "corrections": [], "backup": "sensevoice"}},
}


class Model(BaseHTTPRequestHandler):
    """Chat completions, streamed: one `speak`, then nothing more to do."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_: Any) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/audio/speech"):
            self._answer("audio/wav", _tone(len(body.get("input", "")) / 15))
            return
        last = next((m for m in reversed(body["messages"]) if m["role"] != "system"), {})
        speaking = bool(body.get("tools")) and last.get("role") == "user"
        self.server.prompt = body  # type: ignore[attr-defined]
        if not body.get("stream"):
            self._answer("application/json", json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode())
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        time.sleep(FIRST_TOKEN_S)
        if speaking:
            self._say({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                       "function": {"name": "speak", "arguments": ""}}]})
            written = json.dumps({"message": ANSWER, "mood": "happy"}, ensure_ascii=False)
            for at in range(0, len(written), 4):
                self._say({"tool_calls": [{"index": 0, "function": {"arguments": written[at:at + 4]}}]})
                time.sleep(TOKEN_S)
        self._chunk({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 9}})
        self._raw(b"data: [DONE]\n\n")
        self.wfile.write(b"0\r\n\r\n")

    def _answer(self, kind: str, data: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _say(self, delta: Dict[str, Any]) -> None:
        self._chunk({"choices": [{"index": 0, "delta": delta}]})

    def _chunk(self, data: Dict[str, Any]) -> None:
        self._raw(f"data: {json.dumps(data)}\n\n".encode())

    def _raw(self, data: bytes) -> None:
        self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        self.wfile.flush()


def _tone(seconds: float) -> bytes:
    """A line's worth of quiet hum, as the wav a speech server sends."""
    import io
    import math
    import struct
    import wave
    frames = [int(2000 * math.sin(i / 20)) for i in range(int(24000 * max(0.3, seconds)))]
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(24000)
        file.writeframes(struct.pack(f"<{len(frames)}h", *frames))
    return out.getvalue()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_home(profile: str, model_port: int, assets: Path) -> Path:
    """A folder like a real install's, with the models linked in rather than copied."""
    home = Path(tempfile.mkdtemp(prefix="bea-app-"))
    (home / "data").mkdir()
    for name in ("prompts", "minecraft"):
        shutil.copytree(ROOT / "data" / name, home / "data" / name)
    for name in ("models", "embeddings_cache"):
        if (assets / name).exists():
            (home / "data" / name).symlink_to((assets / name).resolve())
    config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    config.update({"llm_provider": "openai_compat", "openai_compat_model": "scripted",
                   "openai_compat_base_url": f"http://127.0.0.1:{model_port}/v1",
                   "tts_compat_base_url": f"http://127.0.0.1:{model_port}/v1"})
    config["models"] = {role: ["openai_compat:scripted"] for role in ("mind", "background")}
    config.update(PROFILES[profile])
    (home / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return home


class Engine:
    """One `bea --web`, from the moment it is spawned."""

    def __init__(self, bea: List[str], home: Path):
        self.port = free_port()
        self.home = home
        env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        env.update(OWNER, HF_HUB_OFFLINE="1")
        self.log = open(home / "log.txt", "ab")
        self.born = time.perf_counter()
        self.process = subprocess.Popen([*bea, "--web", "--no-tui", "--port", str(self.port)],
                                        cwd=home, env=env, stdout=self.log, stderr=self.log)
        self.cookie = ""

    def ask(self, method: str, path: str, body: Optional[dict] = None, timeout: float = 30.0):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            headers = dict(HEADERS, **({"Cookie": self.cookie} if self.cookie else {}))
            link.request(method, path, json.dumps(body) if body is not None else None, headers)
            answer = link.getresponse()
            data = answer.read()
            return answer.status, dict(answer.getheaders()), data
        finally:
            link.close()

    def answers(self) -> float:
        """Seconds from the spawn until the dashboard answers."""
        while True:
            try:
                if self.ask("GET", "/health", timeout=2)[0] == 200:
                    return time.perf_counter() - self.born
            except OSError:
                pass
            if self.process.poll() is not None:
                raise RuntimeError(f"she never came up, see {self.home}/log.txt")
            time.sleep(0.005)

    def sign_in(self) -> None:
        body = {"username": OWNER["BEA_OWNER_USERNAME"], "password": OWNER["BEA_OWNER_PASSWORD"]}
        status, headers, data = self.ask("POST", "/auth/login", body)
        if status != 200:
            raise RuntimeError(f"sign-in failed: {status} {data[:200]!r}")
        cookie = next(v for k, v in headers.items() if k.lower() == "set-cookie")
        self.cookie = cookie.split(";", 1)[0]

    def settled(self, most: float = 30.0) -> float:
        """Seconds from the spawn until it stops working on its own start."""
        quiet, last, until = 0, self.cpu(), time.perf_counter() + most
        while quiet < 4 and time.perf_counter() < until:
            time.sleep(0.25)
            now = self.cpu()
            quiet, last = (quiet + 1 if now - last < 0.02 else 0), now
        return time.perf_counter() - self.born - 1.0

    def cpu(self) -> float:
        import psutil
        times = psutil.Process(self.process.pid).cpu_times()
        return times.user + times.system

    def memory(self) -> Dict[str, float]:
        """What only this process holds, and everything mapped into it.

        A model read off the disk is in the second figure and not in the first: its pages are
        the disk cache's, and the system takes them back when somebody else needs the room.
        """
        import psutil
        try:
            with open(f"/proc/{self.process.pid}/status", encoding="utf-8") as f:
                facts = dict(line.split(":", 1) for line in f)
            return {"held_mb": int(facts["RssAnon"].split()[0]) / 1024,
                    "mapped_mb": int(facts["VmRSS"].split()[0]) / 1024}
        except OSError:
            full = psutil.Process(self.process.pid).memory_full_info()
            return {"held_mb": full.uss / 1024 ** 2, "mapped_mb": full.rss / 1024 ** 2}

    def stop(self) -> float:
        started = time.perf_counter()
        self.process.send_signal(signal.SIGINT)
        try:
            self.process.wait(30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log.close()
        return time.perf_counter() - started


def one_start(bea: List[str], home: Path, idle: float, turns: int) -> Dict[str, float]:
    engine = Engine(bea, home)
    out: Dict[str, float] = {}
    try:
        out["answers_s"] = engine.answers()
        out["settled_s"] = engine.settled()
        out["start_cpu_s"] = engine.cpu()
        out.update(engine.memory())
        if idle:
            before = engine.cpu()
            time.sleep(idle)
            out["idle_cpu_percent"] = 100 * (engine.cpu() - before) / idle
        if turns:
            engine.sign_in()
            before, took = engine.cpu(), []
            for i in range(turns):
                # a line sent while she is still in the last turn joins it
                time.sleep(0.6)
                started = time.perf_counter()
                status, _, data = engine.ask("POST", "/chat", {"message": f"ciao, come va? {i}"}, 60)
                took.append(time.perf_counter() - started)
                if status != 200 or ANSWER[:10].encode() not in data:
                    raise RuntimeError(f"/chat said {status}: {data[:200]!r}")
            out["turn_ms"] = 1000 * statistics.median(took)
            out["turn_cpu_ms"] = 1000 * (engine.cpu() - before) / turns
            out["after_turns_held_mb"] = engine.memory()["held_mb"]
    finally:
        out["stop_s"] = engine.stop()
    return out


def middle(runs: List[Dict[str, float]]) -> Dict[str, float]:
    # the first run measures more than the others do
    return {key: round(statistics.median(run[key] for run in runs if key in run), 3)
            for key in runs[0]}


def commands(bea: List[str], home: Path, rounds: int) -> Dict[str, float]:
    """How long the command line keeps a person waiting."""
    out = {}
    for words in (["help"], ["config", "show"], ["version"], ["status"], ["--help"]):
        took = []
        for _ in range(rounds):
            started = time.perf_counter()
            subprocess.run([*bea, *words], cwd=home, capture_output=True, env=dict(os.environ))
            took.append(time.perf_counter() - started)
        out[f"bea {' '.join(words)}"] = round(1000 * statistics.median(took), 1)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--profile", action="append", choices=list(PROFILES))
    parser.add_argument("--bea", default=None, help="the `bea` to start (default: this checkout's)")
    parser.add_argument("--models", default=str(ROOT / "data"),
                        help="the folder that holds models/ and embeddings_cache/")
    parser.add_argument("--starts", type=int, default=5)
    parser.add_argument("--idle", type=float, default=10.0, help="seconds of doing nothing, first start only")
    parser.add_argument("--turns", type=int, default=6)
    parser.add_argument("--no-commands", action="store_true")
    parser.add_argument("--keep", action="store_true", help="leave the throwaway folder behind")
    parser.add_argument("--json", default=None)
    args = parser.parse_args()

    bea = [args.bea] if args.bea else [sys.executable, "-m", "src.cli"]
    if not args.bea:
        os.environ["PYTHONPATH"] = str(ROOT)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    results: Dict[str, Any] = {}
    for profile in args.profile or list(PROFILES):
        home = make_home(profile, server.server_port, Path(args.models))
        try:
            # the first start of an install writes files the next ones read
            one_start(bea, home, 0, 0)
            runs = [one_start(bea, home, args.idle if i == 0 else 0,
                              args.turns if i == 0 and profile not in SILENT else 0)
                    for i in range(args.starts)]
            results[profile] = middle(runs)
            if not args.no_commands and profile == (args.profile or list(PROFILES))[0]:
                results["commands_ms"] = commands(bea, home, max(3, args.starts))
        finally:
            if args.keep:
                print(home)
            else:
                shutil.rmtree(home, ignore_errors=True)
    for name, row in results.items():
        print(f"\n{name}")
        for key, value in row.items():
            print(f"  {key:<26}{value:>10}")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
