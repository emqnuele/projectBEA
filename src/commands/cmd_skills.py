"""`bea skills` and `bea presets`: what she is allowed to do, and the usual combinations.

A skill switched on while she runs is armed at once, as the dashboard's toggle
does; switched on while she is stopped, it is written down for the next start.
"""

from typing import Any, Dict, List

from src.commands import output
from src.commands.context import Context


class SkillProblem(ValueError):
    pass


def _labels() -> Dict[str, str]:
    from src.core.settings_schema import SECTIONS

    labels = {sec.key: sec.label for sec in SECTIONS if sec.scope == "skills"}
    labels.update({"monologue": "Idle thoughts", "social_memory": "Social memory",
                   "memory": labels.get("memory", "Memory")})
    return labels


def _offline_skills(ctx: Context) -> Dict[str, Dict[str, Any]]:
    skills = ctx.config().public_skills()
    return {name: {"enabled": bool((block or {}).get("enabled", False)), "active": None,
                   "config": block}
            for name, block in skills.items() if isinstance(block, dict) and "enabled" in block}


def _skills(ctx: Context) -> Dict[str, Dict[str, Any]]:
    if ctx.live():
        return ctx.engine.get("/skills")
    return _offline_skills(ctx)


def cmd_list(ctx: Context) -> int:
    skills = _skills(ctx)
    labels = _labels()
    rows = [{"name": name, "label": labels.get(name, name), "enabled": info.get("enabled"),
             "active": info.get("active")} for name, info in sorted(skills.items())]

    def draw(items: List[Dict[str, Any]]):
        live = any(x["active"] is not None for x in items)
        cols = ("skill", "what", "enabled") + (("running",) if live else ())
        output.table(cols, [(x["name"], x["label"], x["enabled"]) + ((x["active"],) if live else ())
                            for x in items])
        if not live:
            output.info("She is not running: this is what the next start will switch on.")

    output.emit(rows, draw)
    return 0


def _toggle(ctx: Context, state: bool) -> int:
    known = _skills(ctx)
    for name in ctx.args.names:
        if name not in known:
            raise SkillProblem(f"no skill '{name}': one of {', '.join(sorted(known))}")
    live = ctx.live()
    for name in ctx.args.names:
        if live:
            ctx.engine.post(f"/skills/{name}/toggle", params={"enable": str(state).lower()})
        else:
            ctx.config().skills.setdefault(name, {})["enabled"] = state
    if not live:
        ctx.save_config()
    verb = "on" if state else "off"

    def draw(_):
        output.ok(f"{', '.join(ctx.args.names)} switched {verb}" + (" (live)" if live else ""))
        if not live:
            ctx.offline_note()

    output.emit({"changed": ctx.args.names, "enabled": state, "live": live}, draw)
    return 0


def cmd_enable(ctx: Context) -> int:
    return _toggle(ctx, True)


def cmd_disable(ctx: Context) -> int:
    return _toggle(ctx, False)


# --- presets -------------------------------------------------------------------


def _overview(ctx: Context) -> Dict[str, Any]:
    if ctx.live():
        return ctx.engine.get("/presets")
    from src.core import presets

    return presets.overview(ctx.config())


def cmd_presets(ctx: Context) -> int:
    data = _overview(ctx)

    def draw(d):
        current = (d.get("current") or {}).get("key")
        output.table(("preset", "name", "voices", "what it is"),
                     [(("● " if p["key"] == current else "  ") + p["key"], p["label"],
                       [v["key"] for v in p["voices"]], p["blurb"]) for p in d["presets"]])
        output.console.print()
        output.pairs([(w["where"], w["what"]) for w in d.get("where", [])], title="Right now")
        for w in d.get("warnings", []):
            output.warn(w["text"])

    output.emit(data, draw)
    return 0


def cmd_preset_apply(ctx: Context) -> int:
    from src.core import presets

    preset = presets.find(ctx.args.key)
    if preset is None:
        raise SkillProblem(f"no preset '{ctx.args.key}': one of "
                           f"{', '.join(p.key for p in presets.PRESETS)}")
    voice = ctx.args.voice or ""
    if ctx.live():
        ctx.engine.post(f"/presets/{preset.key}", {"voice": voice})
        output.ok(f"{preset.label} applied live")
        return 0
    try:
        presets.configure(ctx.config(), preset, voice)
    except ValueError as e:
        raise SkillProblem(str(e)) from e
    ctx.save_config()
    output.ok(f"{preset.label} applied")
    ctx.offline_note()
    return 0


def register(sub) -> None:
    p = sub.add_parser("skills", help="List and switch her skills (telegram, discord, minecraft...)")
    cs = p.add_subparsers(dest="action", metavar="ACTION", required=True)
    cs.add_parser("list", help="Every skill and whether it is on").set_defaults(func=cmd_list)
    for name, func, text in (("enable", cmd_enable, "Switch skills on"),
                             ("disable", cmd_disable, "Switch skills off")):
        s = cs.add_parser(name, help=text, aliases=["on"] if name == "enable" else ["off"])
        s.add_argument("names", nargs="+", metavar="SKILL")
        s.set_defaults(func=func)

    pr = sub.add_parser("presets", help="The usual setups (companion, streamer, discord...)")
    ps = pr.add_subparsers(dest="action", metavar="ACTION")
    pr.set_defaults(func=cmd_presets)
    ps.add_parser("list", help="The presets and what she does right now").set_defaults(func=cmd_presets)
    a = ps.add_parser("apply", help="Set the switches of a preset")
    a.add_argument("key")
    a.add_argument("--voice", help="one of the voices the preset offers")
    a.set_defaults(func=cmd_preset_apply)
