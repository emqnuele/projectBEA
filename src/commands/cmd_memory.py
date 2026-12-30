"""`bea memory`: what she remembers, read from the terminal.

While she runs, everything comes from her API, recall included. While she is
stopped, the people, the roster and her own lore are read straight from the
database (read-only, it is safe beside a running engine too); recall and
browsing need the embedding model she loads, so those ask for her running.
"""

import datetime as dt
import os
from typing import Any, Dict, List

from src.commands import output
from src.commands.context import Context

SCOPES = ("diary", "conversation", "person", "note", "moment", "event", "matter")


class MemoryProblem(ValueError):
    pass


def _when(ts: Any) -> str:
    try:
        return dt.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return str(ts or "")


def _store(ctx: Context):
    from src.core.memory.store import MemoryStore

    path = (ctx.config().skills.get("memory") or {}).get("db_path", "data/bea.db")
    if not os.path.exists(path):
        raise MemoryProblem(f"There is no memory yet at {path}: she has not been started here.")
    return MemoryStore(path)


def _people_offline(ctx: Context) -> List[Dict[str, Any]]:
    from src.core.affect.rules import warmth_phrase

    store = _store(ctx)
    try:
        return [{
            "person_id": c.person_id, "name": c.primary_name, "names": c.display_names,
            "identities": c.identities, "facts": c.facts, "attitude": c.bea_attitude,
            "mood": warmth_phrase(c.warmth), "reason": c.promoted_reason,
            "created_at": c.created_at, "last_updated": c.last_updated,
        } for c in store.people.all()]
    finally:
        store.close()


def cmd_overview(ctx: Context) -> int:
    if ctx.live():
        data = ctx.engine.get("/memory/overview")
    else:
        store = _store(ctx)
        try:
            data = {"people": store.people.count(), "roster": store.roster.count(),
                    "memories": None, "hot_facts": len(store.hot.active()),
                    "self_facts": len(store.selflore.facts()), "rag_ready": None}
        finally:
            store.close()
    labels = {"people": "people cards", "roster": "people seen", "memories": "memories (recall)",
              "hot_facts": "hot facts", "self_facts": "facts about herself",
              "rag_ready": "recall ready"}
    output.emit(data, lambda d: output.pairs([(labels.get(k, k), v) for k, v in d.items()],
                                             title="Memory"))
    return 0


def _matches(person: Dict[str, Any], needle: str) -> bool:
    needle = needle.lower()
    hay = [person.get("name") or "", person.get("person_id") or "",
           *(person.get("names") or []), *(person.get("identities") or [])]
    return any(needle in str(h).lower() for h in hay)


def cmd_people(ctx: Context) -> int:
    people = ctx.engine.get("/memory/people") if ctx.live() else _people_offline(ctx)
    if ctx.args.name:
        people = [p for p in people if _matches(p, ctx.args.name)]
        if not people:
            raise MemoryProblem(f"nobody called '{ctx.args.name}'")

    def card(p):
        output.console.rule(f"[bold]{p['name']}[/bold]  [dim]{p['person_id']}[/dim]", align="left")
        output.pairs([
            ("also known as", [n for n in p.get("names") or [] if n != p["name"]]),
            ("accounts", p.get("identities")),
            ("attitude", p.get("attitude") or None),
            ("lately", p.get("mood") or None),
            ("why a card", p.get("reason") or None),
            ("updated", _when(p.get("last_updated"))),
        ])
        for fact in p.get("facts") or []:
            output.console.print(f"  • {fact}", markup=False)
        output.console.print()

    def draw(items):
        if ctx.args.name or len(items) <= 3:
            for p in items:
                card(p)
            return
        output.table(("name", "also known as", "facts", "lately", "updated"),
                     [(p["name"], [n for n in p.get("names") or [] if n != p["name"]],
                       len(p.get("facts") or []), p.get("mood") or None, _when(p.get("last_updated")))
                      for p in sorted(items, key=lambda x: -(x.get("last_updated") or 0))])
        output.info("One card in full: `bea memory people NAME`.")

    output.emit(people, draw)
    return 0


def cmd_roster(ctx: Context) -> int:
    limit = ctx.args.limit
    if ctx.live():
        rows = ctx.engine.get("/memory/roster", params={"limit": limit})
    else:
        store = _store(ctx)
        try:
            rows = [{
                "identity": e.identity, "name": e.display_name, "platform": e.platform,
                "first_seen": e.first_seen, "last_seen": e.last_seen,
                "message_count": e.message_count, "session_count": e.session_count,
                "donation_total": e.donation_total, "promoted": e.promoted,
                "marked": e.marked_by_bea, "person_id": e.person_id,
            } for e in store.roster.all()[:limit]]
        finally:
            store.close()
    output.emit(rows, lambda r: output.table(
        ("name", "platform", "messages", "sessions", "last seen", "card"),
        [(x["name"], x["platform"], x["message_count"], x["session_count"],
          _when(x["last_seen"]), x["person_id"]) for x in r]))
    return 0


def cmd_self(ctx: Context) -> int:
    if ctx.live():
        data = ctx.engine.get("/memory/self")
    else:
        store = _store(ctx)
        try:
            data = {"facts": store.selflore.facts(), "profile": store.selflore.profile(),
                    "hot_facts": [{"text": f.text, "source": f.source, "expires_at": f.expires_at}
                                  for f in store.hot.active()]}
        finally:
            store.close()

    def draw(d):
        if d.get("profile"):
            output.pairs(list(d["profile"].items()), title="How she sees herself")
        output.console.print("[bold]What she knows about herself[/bold]")
        output.bullets(d.get("facts") or ["(nothing yet)"])
        if d.get("hot_facts"):
            output.console.print("[bold]Right now[/bold]")
            output.bullets([f"{f['text']}  ({f['source']}, until {_when(f['expires_at'])})"
                            for f in d["hot_facts"]])

    output.emit(data, draw)
    return 0


def cmd_search(ctx: Context) -> int:
    engine = ctx.need_live("Recall")
    data = engine.get("/memory/search", params={"q": " ".join(ctx.args.query), "k": ctx.args.k})

    def draw(d):
        for title, key in (("Facts", "facts"), ("What she said", "hers")):
            output.table(("sim", "who", "when", "text"),
                         [(f"{r['similarity']:.2f}", r.get("who"), _when(r.get("created_at")), r["text"])
                          for r in d.get(key) or []], title=title)

    output.emit(data, draw)
    return 0


def cmd_browse(ctx: Context) -> int:
    engine = ctx.need_live("Browsing her memory")
    rows = engine.get("/memory/browse", params={"scope": ctx.args.scope, "limit": ctx.args.limit})

    def draw(items):
        for r in items:
            output.console.rule(f"{_when(r.get('created_at'))}  [dim]{r.get('scope_key') or ''}[/dim]",
                                align="left")
            output.console.print(r["text"], markup=False)

    output.emit(rows, draw)
    return 0


def cmd_save(ctx: Context) -> int:
    result = ctx.need_live("Saving the current conversation").post("/memory/save")
    output.emit(result, lambda r: (output.ok if r.get("status") == "success" else output.warn)(
        r.get("message", "")))
    return 0


def register(sub) -> None:
    p = sub.add_parser("memory", help="What she remembers: people, roster, herself, recall")
    p.set_defaults(func=cmd_overview)
    cs = p.add_subparsers(dest="action", metavar="ACTION")
    cs.add_parser("overview", help="How much she is holding").set_defaults(func=cmd_overview)
    pe = cs.add_parser("people", help="The people cards, or one in full")
    pe.add_argument("name", nargs="?", help="any of their names or accounts")
    pe.set_defaults(func=cmd_people)
    ro = cs.add_parser("roster", help="Everyone she has seen, with counts")
    ro.add_argument("--limit", type=int, default=60)
    ro.set_defaults(func=cmd_roster)
    cs.add_parser("self", help="What she knows about herself").set_defaults(func=cmd_self)
    se = cs.add_parser("search", help="Semantic recall, the way she remembers")
    se.add_argument("query", nargs="+")
    se.add_argument("-k", type=int, default=8)
    se.set_defaults(func=cmd_search)
    br = cs.add_parser("browse", help="The latest entries of the diary, conversations or people")
    br.add_argument("scope", nargs="?", default="diary", choices=SCOPES)
    br.add_argument("--limit", type=int, default=10)
    br.set_defaults(func=cmd_browse)
    cs.add_parser("save", help="Write the current conversation to memory now").set_defaults(
        func=cmd_save)
