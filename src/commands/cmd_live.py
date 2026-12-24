"""The commands that talk to her while she runs: status, chat, the event log,
sessions, the stream plan, dreams, usage, Minecraft and the probes.
"""

import datetime as dt
import time
import webbrowser
from typing import Any, Dict, List

from src.commands import output
from src.commands.client import SLOW_TIMEOUT
from src.commands.context import Context

CATEGORY_STYLE = {"input": "cyan", "output": "green", "thought": "magenta", "skill": "blue",
                  "tool": "yellow", "error": "red", "system": "dim"}


def _when(ts: Any, with_date: bool = False) -> str:
    try:
        moment = dt.datetime.fromtimestamp(float(ts))
    except (TypeError, ValueError, OSError):
        return str(ts or "")
    return moment.strftime("%Y-%m-%d %H:%M" if with_date else "%H:%M:%S")


def _uptime(seconds: float) -> str:
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    return f"{hours}h {rest // 60:02d}m" if hours else f"{rest // 60}m {rest % 60:02d}s"


# --- status ----------------------------------------------------------------------


def cmd_status(ctx: Context) -> int:
    engine = ctx.engine
    if not engine.running():
        data = {"running": False, "url": engine.url}
        output.emit(data, lambda d: (output.fail(f"She is not running ({d['url']})."),
                                     output.info("Start her with `bea web`.")))
        return 3
    data = {"running": True, "url": engine.url, **engine.get("/overview")}

    def draw(d):
        st, eng, mem, ses = d["status"], d["engine"], d["memory"], d["session"]
        state = "sleeping" if st.get("is_sleeping") else ("speaking" if st.get("is_speaking") else "awake")
        output.console.print(f"[bold green]●[/bold green] [bold]running[/bold] at {d['url']}  "
                             f"[dim]v{st.get('version')} · up {_uptime(st.get('uptime'))} · {state}[/dim]")
        output.pairs([
            ("mind", f"{eng.get('llm_provider')} · {eng.get('model')}"),
            ("voice", eng.get("tts_provider")),
            ("ears", eng.get("stt_provider")),
            ("language", eng.get("language")),
            ("OBS", eng.get("obs_connected")),
            ("skills on", [s["name"] for s in d.get("skills", []) if s.get("enabled")]),
            ("session", f"{ses.get('title') or ses.get('id')} ({ses.get('message_count')} messages)"),
            ("memory", f"{mem.get('people')} people, {mem.get('roster')} seen, "
                       f"{mem.get('memories')} memories"),
            ("plan", (d.get("plan") or {}).get("directive") or None),
        ])
        ctxw = d.get("context") or {}
        if ctxw.get("enabled") and ctxw.get("tokens") is not None:
            output.info(f"context window: {ctxw.get('tokens'):,} tokens")

    output.emit(data, draw)
    return 0


def cmd_open(ctx: Context) -> int:
    url = ctx.engine.url
    if not ctx.engine.running():
        output.warn(f"She is not running at {url}: start her with `bea web` first.")
        return 3
    from src.commands import browser

    link = browser.link_to(url)
    if browser.there_is_one():
        webbrowser.open(link)
        output.ok(f"Opened {url}")
    else:
        output.info(f"Open this in a browser: {link}")
    return 0


# --- talking -----------------------------------------------------------------------


def _say(engine, message: str) -> Dict[str, Any]:
    result = engine.post("/chat", {"message": message}, timeout=SLOW_TIMEOUT)
    return (result or {}).get("response") or {}


def cmd_chat(ctx: Context) -> int:
    engine = ctx.need_live("Talking to her")
    if ctx.args.message:
        reply = _say(engine, " ".join(ctx.args.message))
        output.emit(reply, lambda r: output.console.print(r.get("content") or "(silence)",
                                                          markup=False))
        return 0
    output.info("Talking to her. Empty line or ctrl+d to stop, /stop interrupts her.")
    while True:
        try:
            line = output.console.input("[bold cyan]you ›[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            output.console.print()
            return 0
        if not line:
            return 0
        if line in ("/stop", "/interrupt"):
            engine.post("/interrupt")
            continue
        with output.console.status("…"):
            reply = _say(engine, line)
        output.console.print("[bold magenta]her ›[/bold magenta] ", end="")
        output.console.print(reply.get("content") or "(silence)", markup=False)


def cmd_interrupt(ctx: Context) -> int:
    ctx.need_live("Interrupting her").post("/interrupt")
    output.ok("Interrupted")
    return 0


# --- the event log -----------------------------------------------------------------


def _print_event(event: Dict[str, Any]) -> None:
    category = str(event.get("category", ""))
    style = CATEGORY_STYLE.get(category, "white")
    output.console.print(
        f"[dim]{_when(event.get('timestamp'))}[/dim] [{style}]{category:<7}[/{style}] "
        f"[bold]{event.get('source', '')}[/bold] ", end="")
    output.console.print(str(event.get("message", "")), markup=False)


def cmd_logs(ctx: Context) -> int:
    engine = ctx.need_live("Reading her log")
    wanted = set(ctx.args.category or [])

    def keep(e: Dict[str, Any]) -> bool:
        return "live" not in e and (not wanted or e.get("category") in wanted)

    if not ctx.args.follow:
        events = [e for e in engine.get("/events", params={"limit": ctx.args.limit}) if keep(e)]
        output.emit(events, lambda es: [_print_event(e) for e in es])
        return 0
    try:
        for event in engine.stream("/events/stream", params={"backlog": ctx.args.limit}):
            if not keep(event):
                continue
            if output.json_mode():
                output.emit(event)
            else:
                _print_event(event)
    except KeyboardInterrupt:
        pass
    return 0


# --- sessions ------------------------------------------------------------------------


def cmd_sessions(ctx: Context) -> int:
    rows = ctx.need_live("Listing sessions").get("/sessions")
    output.emit(rows, lambda r: output.table(
        ("", "id", "title", "messages", "updated"),
        [("●" if s.get("active") else "", s.get("id"), s.get("title"),
          s.get("message_count", s.get("messages")), s.get("updated_at") or s.get("created_at"))
         for s in r]))
    return 0


def cmd_session_new(ctx: Context) -> int:
    result = ctx.need_live("A new session").post("/sessions")
    output.emit(result, lambda r: output.ok(f"New session {r.get('session_id')}"))
    return 0


def cmd_session_open(ctx: Context) -> int:
    ctx.need_live("Switching session").post(f"/sessions/{ctx.args.id}/activate")
    output.ok(f"Session {ctx.args.id} is the active one")
    return 0


def cmd_session_show(ctx: Context) -> int:
    rows = ctx.need_live("Reading a session").get(f"/sessions/{ctx.args.id}/messages")

    def draw(items):
        for m in items[-ctx.args.limit:]:
            who = "[bold magenta]her[/bold magenta]" if m.get("role") == "assistant" else \
                f"[bold cyan]{m.get('name') or m.get('role')}[/bold cyan]"
            output.console.print(f"{who} ", end="")
            output.console.print(str(m.get("content", "")), markup=False)

    output.emit(rows, draw)
    return 0


def cmd_session_rename(ctx: Context) -> int:
    ctx.need_live("Renaming a session").patch(f"/sessions/{ctx.args.id}",
                                             {"title": " ".join(ctx.args.title)})
    output.ok("Renamed")
    return 0


def cmd_session_delete(ctx: Context) -> int:
    ctx.need_live("Deleting a session").delete(f"/sessions/{ctx.args.id}")
    output.ok(f"Deleted {ctx.args.id}")
    return 0


# --- the stream plan -------------------------------------------------------------------


def _draw_plan(d: Dict[str, Any]) -> None:
    output.pairs([("directive", d.get("directive") or None)], title="Plan")
    output.table(("id", "status", "objective", "detail", "outcome"),
                 [(o.get("id"), o.get("status"), o.get("text"), o.get("detail") or None,
                   o.get("outcome") or None) for o in d.get("objectives", [])])


def cmd_plan(ctx: Context) -> int:
    output.emit(ctx.need_live("The plan").get("/plan"), _draw_plan)
    return 0


def cmd_plan_directive(ctx: Context) -> int:
    data = ctx.need_live("The plan").post("/plan/directive", {"text": " ".join(ctx.args.text)})
    output.emit(data, _draw_plan)
    return 0


def cmd_plan_add(ctx: Context) -> int:
    data = ctx.need_live("The plan").post(
        "/plan/objectives", {"text": " ".join(ctx.args.text), "detail": ctx.args.detail or ""})
    output.emit(data, _draw_plan)
    return 0


def _plan_update(ctx: Context, **changes) -> int:
    body = {k: v for k, v in changes.items() if v is not None}
    data = ctx.need_live("The plan").patch(f"/plan/objectives/{ctx.args.id}", body)
    output.emit(data, _draw_plan)
    return 0


def cmd_plan_update(ctx: Context) -> int:
    return _plan_update(ctx, text=ctx.args.text, detail=ctx.args.detail,
                        status=ctx.args.status, outcome=ctx.args.outcome)


def cmd_plan_done(ctx: Context) -> int:
    return _plan_update(ctx, status="done", outcome=ctx.args.outcome)


def cmd_plan_drop(ctx: Context) -> int:
    return _plan_update(ctx, status="dropped", outcome=ctx.args.outcome)


def cmd_plan_remove(ctx: Context) -> int:
    output.emit(ctx.need_live("The plan").delete(f"/plan/objectives/{ctx.args.id}"), _draw_plan)
    return 0


def cmd_plan_reset(ctx: Context) -> int:
    output.emit(ctx.need_live("The plan").post("/plan/reset"), _draw_plan)
    return 0


# --- dreams -----------------------------------------------------------------------------


def cmd_dream_run(ctx: Context) -> int:
    engine = ctx.need_live("Dreaming")
    with output.console.status("She is dreaming…"):
        result = engine.post("/dream/run", timeout=SLOW_TIMEOUT * 4)
    output.emit(result, lambda r: (output.ok if r.get("status") == "success" else output.warn)(
        f"Dream {r.get('status')}: {r.get('result')}"))
    return 0


def cmd_dream_wake(ctx: Context) -> int:
    ctx.need_live("Waking her").post("/dream/wake")
    output.ok("She is awake")
    return 0


def cmd_dreams(ctx: Context) -> int:
    data = ctx.need_live("Her dreams").get("/dreams", params={"limit": ctx.args.limit})
    dreams = data.get("dreams", [])
    output.emit(dreams, lambda ds: output.table(
        ("id", "when", "summary"),
        [(d.get("id"), _when(d.get("started_at") or d.get("created_at"), True),
          d.get("summary") or d.get("outcome") or d.get("status")) for d in ds]))
    return 0


def cmd_dream_show(ctx: Context) -> int:
    data = ctx.need_live("Her dreams").get(f"/dreams/{ctx.args.id}")
    output.emit(data, lambda d: output.pairs(d.items(), title=f"Dream {ctx.args.id}"))
    return 0


# --- usage, context ------------------------------------------------------------------------


def cmd_usage(ctx: Context) -> int:
    engine = ctx.need_live("Usage")
    if ctx.args.jobs:
        since = time.time() - ctx.args.hours * 3600
        data = engine.get("/usage/jobs", params={"since": since, "limit": ctx.args.limit})
        output.emit(data.get("jobs", []))
        return 0
    data = engine.get("/usage", params={"hours": ctx.args.hours})
    rows: List[Dict[str, Any]] = data.get("rows", [])

    def draw(rs):
        totals: Dict[str, Dict[str, float]] = {}
        for r in rs:
            key = str(r.get("model") or r.get("purpose") or "?")
            t = totals.setdefault(key, {"calls": 0, "in": 0, "out": 0, "cost": 0.0})
            t["calls"] += r.get("calls", 0) or 0
            t["in"] += r.get("input_tokens", 0) or r.get("prompt_tokens", 0) or 0
            t["out"] += r.get("output_tokens", 0) or r.get("completion_tokens", 0) or 0
            t["cost"] += r.get("cost", 0.0) or 0.0
        output.table(("model", "calls", "tokens in", "tokens out", "cost"),
                     [(k, int(v["calls"]), f"{int(v['in']):,}", f"{int(v['out']):,}",
                       f"${v['cost']:.4f}") for k, v in sorted(totals.items())],
                     title=f"Last {ctx.args.hours}h")

    output.emit(rows, draw)
    return 0


def cmd_context(ctx: Context) -> int:
    data = ctx.need_live("The context window").get("/context")
    output.emit(data, lambda d: output.pairs(d.items(), title="Context window"))
    return 0


# --- minecraft, probes ---------------------------------------------------------------------


def cmd_mc_now(ctx: Context) -> int:
    data = ctx.need_live("Minecraft").get("/minecraft/now")
    output.emit(data, lambda d: output.pairs(d.items(), title="Minecraft"))
    return 0


def cmd_mc_ask(ctx: Context) -> int:
    ctx.need_live("Minecraft").post("/minecraft/ask")
    output.ok("Asked her what she is doing")
    return 0


def cmd_mc_stop(ctx: Context) -> int:
    data = ctx.need_live("Minecraft").post("/minecraft/stop")
    output.emit(data, lambda d: output.ok(f"Stopped: {d.get('detail')}"))
    return 0


def cmd_test(ctx: Context) -> int:
    engine = ctx.need_live("The probes")
    targets = ctx.args.targets or ["llm", "tts", "obs"]
    results = {}
    for target in targets:
        with output.console.status(f"testing {target}…"):
            results[target] = engine.post(f"/test/{target}", timeout=SLOW_TIMEOUT)

    def draw(rs):
        for name, r in rs.items():
            (output.ok if r.get("ok") else output.fail)(f"{name}: {r.get('message')}")
            if r.get("detail"):
                output.info(f"   {r['detail']}")

    output.emit(results, draw)
    return 0 if all(r.get("ok") for r in results.values()) else 1


def register(sub) -> None:
    sub.add_parser("status", help="Is she running, and how is she").set_defaults(func=cmd_status)
    sub.add_parser("open", help="Open the dashboard in the browser").set_defaults(func=cmd_open)

    ch = sub.add_parser("chat", help="Talk to her (one message, or a conversation)")
    ch.add_argument("message", nargs="*")
    ch.set_defaults(func=cmd_chat)
    sub.add_parser("interrupt", help="Stop her mid-sentence").set_defaults(func=cmd_interrupt)

    lg = sub.add_parser("logs", help="Her event log (thoughts, tools, messages, errors)")
    lg.add_argument("-f", "--follow", action="store_true", help="keep printing as it happens")
    lg.add_argument("-n", "--limit", type=int, default=50)
    lg.add_argument("-c", "--category", action="append",
                    choices=sorted(CATEGORY_STYLE), help="only these (repeatable)")
    lg.set_defaults(func=cmd_logs)

    se = sub.add_parser("sessions", help="Conversations: list, new, open, show, rename, delete")
    se.set_defaults(func=cmd_sessions)
    ss = se.add_subparsers(dest="action", metavar="ACTION")
    ss.add_parser("list").set_defaults(func=cmd_sessions)
    ss.add_parser("new", help="Start a fresh conversation").set_defaults(func=cmd_session_new)
    for name, func, text in (("open", cmd_session_open, "Make it the active one"),
                             ("delete", cmd_session_delete, "Delete a session")):
        x = ss.add_parser(name, help=text)
        x.add_argument("id")
        x.set_defaults(func=func)
    sh = ss.add_parser("show", help="Read a session")
    sh.add_argument("id")
    sh.add_argument("-n", "--limit", type=int, default=50)
    sh.set_defaults(func=cmd_session_show)
    rn = ss.add_parser("rename")
    rn.add_argument("id")
    rn.add_argument("title", nargs="+")
    rn.set_defaults(func=cmd_session_rename)

    pl = sub.add_parser("plan", help="The stream plan: directive and objectives")
    pl.set_defaults(func=cmd_plan)
    ps = pl.add_subparsers(dest="action", metavar="ACTION")
    ps.add_parser("show").set_defaults(func=cmd_plan)
    d = ps.add_parser("directive", help="Set the standing directive (empty clears it)")
    d.add_argument("text", nargs="*")
    d.set_defaults(func=cmd_plan_directive)
    a = ps.add_parser("add", help="Add an objective")
    a.add_argument("text", nargs="+")
    a.add_argument("--detail")
    a.set_defaults(func=cmd_plan_add)
    for name, func in (("done", cmd_plan_done), ("drop", cmd_plan_drop)):
        x = ps.add_parser(name, help=f"Mark an objective {name}")
        x.add_argument("id", type=int)
        x.add_argument("--outcome")
        x.set_defaults(func=func)
    up = ps.add_parser("update", help="Change an objective")
    up.add_argument("id", type=int)
    up.add_argument("--text")
    up.add_argument("--detail")
    up.add_argument("--status")
    up.add_argument("--outcome")
    up.set_defaults(func=cmd_plan_update)
    rm = ps.add_parser("remove", help="Delete an objective")
    rm.add_argument("id", type=int)
    rm.set_defaults(func=cmd_plan_remove)
    ps.add_parser("reset", help="Throw the whole plan away").set_defaults(func=cmd_plan_reset)

    dr = sub.add_parser("dream", help="Her sleep: run a dream, wake her, read past dreams")
    ds = dr.add_subparsers(dest="action", metavar="ACTION", required=True)
    ds.add_parser("run", help="Put her to sleep and consolidate now").set_defaults(func=cmd_dream_run)
    ds.add_parser("wake", help="Wake her up").set_defaults(func=cmd_dream_wake)
    dl = ds.add_parser("list", help="Past dreams")
    dl.add_argument("--limit", type=int, default=20)
    dl.set_defaults(func=cmd_dreams)
    dsh = ds.add_parser("show", help="One dream in full")
    dsh.add_argument("id", type=int)
    dsh.set_defaults(func=cmd_dream_show)

    us = sub.add_parser("usage", help="Tokens and cost")
    us.add_argument("--hours", type=int, default=24)
    us.add_argument("--jobs", action="store_true", help="the individual turns, dearest first")
    us.add_argument("--limit", type=int, default=30)
    us.set_defaults(func=cmd_usage)
    sub.add_parser("context", help="Her context window").set_defaults(func=cmd_context)

    mc = sub.add_parser("minecraft", help="Her game: what she is doing, ask her, stop her")
    ms = mc.add_subparsers(dest="action", metavar="ACTION")
    mc.set_defaults(func=cmd_mc_now)
    ms.add_parser("now", help="What she is doing").set_defaults(func=cmd_mc_now)
    ms.add_parser("ask", help="Ask her for a word about it").set_defaults(func=cmd_mc_ask)
    ms.add_parser("stop", help="Put her hands down").set_defaults(func=cmd_mc_stop)

    te = sub.add_parser("test", help="Probe the model, voice, OBS or VTube Studio")
    te.add_argument("targets", nargs="*", choices=["llm", "tts", "obs", "vts"], metavar="TARGET",
                    help="llm, tts, obs, vts (default: llm tts obs)")
    te.set_defaults(func=cmd_test)
