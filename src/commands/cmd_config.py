"""`bea config`: read and change every setting, by its dotted name.

A key is written the way config.json nests it, with `skills.` optional:

    bea config set llm_provider groq
    bea config set telegram.enabled true          # same as skills.telegram.enabled
    bea config set consciousness.idle_after 300
    bea config set models.mind '["groq:llama-3.3-70b-versatile"]'

Values are checked by the rules the dashboard is held to, so a port cannot be
saved as a word here either. Secrets are refused here and pointed at
`bea secrets`, which keeps them out of the shell history and out of config.json.
"""

import copy
import dataclasses
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.commands import output
from src.commands.context import Context

# what a path's first segment may be besides a field: a skill block, `skills.` left out
SKILLS = "skills"
UNSET = object()


class KeyProblem(ValueError):
    pass


# --- reading the schema -----------------------------------------------------


def _sections():
    from src.core.settings_schema import SECTIONS

    return {sec.key: sec for sec in SECTIONS}


def _fields() -> Dict[str, Any]:
    from src.core.config import BrainConfig

    return {f.name: f for f in dataclasses.fields(BrainConfig)}


def _default_of(name: str) -> Any:
    f = _fields()[name]
    if f.default is not dataclasses.MISSING:
        return copy.deepcopy(f.default)
    if f.default_factory is not dataclasses.MISSING:  # type: ignore[misc]
        return f.default_factory()  # type: ignore[misc]
    return None


def split_key(key: str, config_view: Dict[str, Any]) -> List[str]:
    """`telegram.enabled` -> ["skills", "telegram", "enabled"]; fields stay as they are."""
    parts = [p for p in key.strip().split(".") if p]
    if not parts:
        raise KeyProblem("an empty key")
    fields = _fields()
    if parts[0] in fields:
        return parts
    skills = config_view.get(SKILLS) or {}
    sections = _sections()
    if parts[0] in skills or (parts[0] in sections and sections[parts[0]].scope == SKILLS):
        return [SKILLS, *parts]
    raise KeyProblem(f"unknown setting '{parts[0]}' (see `bea config show`)")


def dig(data: Any, parts: List[str]) -> Any:
    for part in parts:
        if not isinstance(data, dict) or part not in data:
            return UNSET
        data = data[part]
    return data


def _secret_path(parts: List[str]) -> Optional[str]:
    from src.core.config import SECRET_ENV_VARS

    if parts[0] == SKILLS and len(parts) == 3:
        path = f"{parts[1]}.{parts[2]}"
    elif len(parts) == 1:
        path = parts[0]
    else:
        return None
    return path if path in SECRET_ENV_VARS else None


# --- turning what was typed into a value --------------------------------------


def _declared(parts: List[str]):
    """The schema's Setting for this key, when it declares one."""
    sections = _sections()
    if parts[0] == SKILLS and len(parts) == 3:
        sec = sections.get(parts[1])
        if sec is not None and sec.scope == SKILLS:
            return sec, sec.get(parts[2])
    if len(parts) == 2:
        sec = sections.get(parts[0])
        if sec is not None and sec.scope != SKILLS:
            return sec, sec.get(parts[1])
    return None, None


def typed(raw: str, current: Any) -> Any:
    """The value as the type it is replacing, or as JSON when there is nothing to go by."""
    from src.core.settings_schema import _as_bool, _as_number

    if isinstance(current, bool):
        return _as_bool(raw)
    if isinstance(current, int):
        try:
            return _as_number(raw, int)
        except ValueError:
            return _as_number(raw, float)
    if isinstance(current, float):
        return _as_number(raw, float)
    if isinstance(current, (list, dict)):
        try:
            value = json.loads(raw)
        except ValueError:
            if isinstance(current, list):
                return [part.strip() for part in raw.split(",") if part.strip()]
            raise ValueError("expected JSON") from None
        if not isinstance(value, type(current)):
            raise ValueError(f"expected a {'list' if isinstance(current, list) else 'JSON object'}")
        return value
    if isinstance(current, str):
        return raw
    # nothing to go by: `true`, `3`, `[..]` mean what they say, anything else is text
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def nest(parts: List[str], value: Any) -> Dict[str, Any]:
    out: Any = value
    for part in reversed(parts):
        out = {part: out}
    return out


# --- applying ------------------------------------------------------------------


def _merge(into: Dict[str, Any], incoming: Dict[str, Any]) -> None:
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            _merge(into[key], value)
        else:
            into[key] = value


def build_payloads(changes: List[Tuple[List[str], Any]]):
    """Groups changes into schema sections (validated per section) and the rest."""
    sections: Dict[str, Dict[str, Any]] = {}
    rest: Dict[str, Any] = {}
    for parts, value in changes:
        sec, setting = _declared(parts)
        if sec is not None and setting is not None:
            sections.setdefault(sec.key, {})[setting.key] = value
        else:
            _merge(rest, nest(parts, value))
    return sections, rest


def apply_changes(ctx: Context, changes: List[Tuple[List[str], Any]]) -> Dict[str, Any]:
    """All or nothing per call where it can be: everything is validated before any write."""
    sections, rest = build_payloads(changes)
    report: Dict[str, Any] = {"live": False, "restart_required": False, "warnings": []}

    if ctx.live():
        engine = ctx.engine
        report["live"] = True
        if rest:
            result = engine.post("/config", {"config": rest}) or {}
            report["restart_required"] |= bool(result.get("restart_required"))
            report["warnings"] += list(result.get("warnings") or [])
        for key, payload in sections.items():
            result = engine.post(f"/settings/{key}", payload) or {}
            report["restart_required"] |= bool(result.get("restart_required"))
        return report

    from src.core import secrets as secret_store
    from src.core.config_write import WriteRejected, plan_config, section_secrets
    from src.core.settings_schema import ValidationError, plan_section, restart_needed, write_section

    config = ctx.config()
    # `server` decides who may reach her: never over http, but this is the owner at the machine
    server = rest.pop("server", None)
    try:
        plan = plan_config(config, rest) if rest else None
        staged = {key: plan_section(config, key, payload) for key, payload in sections.items()}
    except (WriteRejected, ValidationError) as e:
        raise KeyProblem(str(e)) from e
    if server is not None:
        if not isinstance(server, dict):
            raise KeyProblem("server: expected an object")
        from src.web.security.policy import StartupRefused, resolve

        trial = {**(config.server or {}), **server}
        try:
            resolve(trial, {}, "127.0.0.1", 8000)
        except StartupRefused as e:
            raise KeyProblem(f"server: {e}") from e

    secrets: Dict[str, str] = {}
    if plan is not None:
        secrets.update(plan.secrets)
    for key, changed in staged.items():
        secrets.update(section_secrets(key, changed))
    if secrets:
        secret_store.persist(secrets)

    if plan is not None:
        plan.apply(config)
        report["restart_required"] |= plan.restart_required
        report["warnings"] += list(plan.warnings)
    for key, changed in staged.items():
        write_section(config, key, changed)
        report["restart_required"] |= restart_needed(key, changed)
    if server is not None:
        config.server = {**(config.server or {}), **server}
    ctx.save_config()
    return report


def _report(report: Dict[str, Any], what: str) -> None:
    output.ok(what + (" (applied live)" if report["live"] else ""))
    for warning in report.get("warnings") or []:
        output.warn(warning)
    if report.get("restart_required"):
        output.warn("This one needs a restart to take effect.")
    elif not report["live"]:
        output.info("Saved to the files: it takes effect the next time she starts.")


# --- the commands --------------------------------------------------------------


def cmd_path(ctx: Context) -> int:
    from src.core.paths import CONFIG_FILE, ENV_FILE

    data = {"config": str(Path(CONFIG_FILE).resolve()), "env": str(Path(ENV_FILE).resolve())}
    output.emit(data, lambda d: output.pairs(d.items()))
    return 0


def _flatten(data: Any, prefix: str = "") -> List[Tuple[str, Any]]:
    if isinstance(data, dict) and data:
        out: List[Tuple[str, Any]] = []
        for key in data:
            out += _flatten(data[key], f"{prefix}.{key}" if prefix else key)
        return out
    return [(prefix, data)]


def cmd_show(ctx: Context) -> int:
    view = ctx.public_config()
    key = ctx.args.key
    if not key:
        if output.json_mode():
            output.emit(view)
            return 0
        simple = [(k, v) for k, v in view.items() if not isinstance(v, (dict, list))]
        blocks = [k for k, v in view.items() if isinstance(v, dict)]
        output.pairs(simple, title="Settings")
        output.console.print()
        output.info("Blocks: " + ", ".join(blocks))
        output.info("Skills: " + ", ".join(sorted((view.get(SKILLS) or {}).keys())))
        output.info("Show one with `bea config show <name>`; every key with `bea config show --flat`.")
        return 0
    parts = split_key(key, view)
    value = dig(view, parts)
    if value is UNSET:
        raise KeyProblem(f"'{key}' is not set")
    if isinstance(value, dict) and not output.json_mode():
        output.pairs(_flatten(value), title=".".join(parts))
    else:
        output.emit(value, lambda v: output.console.print(v if isinstance(v, str) else json.dumps(v)))
    return 0


def cmd_flat(ctx: Context) -> int:
    rows = _flatten(ctx.public_config())
    output.emit(dict(rows), lambda _: output.pairs(rows))
    return 0


def cmd_get(ctx: Context) -> int:
    view = ctx.public_config()
    parts = split_key(ctx.args.key, view)
    value = dig(view, parts)
    if value is UNSET:
        raise KeyProblem(f"'{ctx.args.key}' is not set")
    # bare for scripts: `$(bea config get llm_provider)` must not carry markup
    if isinstance(value, str) and not output.json_mode():
        sys.stdout.write(value + "\n")
    else:
        sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    return 0


def _parse_assignments(pairs_in: List[str]) -> List[Tuple[str, str]]:
    """`a b c d` or `a=b c=d`, either spelling."""
    if pairs_in and all("=" in item for item in pairs_in):
        return [tuple(item.split("=", 1)) for item in pairs_in]  # type: ignore[misc]
    if len(pairs_in) % 2:
        raise KeyProblem("give key and value in pairs: bea config set KEY VALUE [KEY VALUE ...]")
    return [(pairs_in[i], pairs_in[i + 1]) for i in range(0, len(pairs_in), 2)]


def cmd_set(ctx: Context) -> int:
    view = ctx.public_config()
    changes: List[Tuple[List[str], Any]] = []
    for key, raw in _parse_assignments(ctx.args.assignments):
        parts = split_key(key, view)
        if _secret_path(parts):
            raise KeyProblem(f"'{key}' is a secret: use `bea secrets set {key}` so it goes to .env.")
        _, setting = _declared(parts)
        current = dig(view, parts)
        if setting is not None:
            value: Any = raw   # the schema coerces it, with its bounds and choices
        else:
            try:
                value = typed(raw, None if current is UNSET else current)
            except ValueError as e:
                raise KeyProblem(f"{key}: {e}") from e
        changes.append((parts, value))
    report = apply_changes(ctx, changes)
    output.emit({**report, "changed": [".".join(p) for p, _ in changes]},
                lambda _: _report(report, "Saved " + ", ".join(".".join(p) for p, _ in changes)))
    return 0


def cmd_unset(ctx: Context) -> int:
    """Back to the shipped default."""
    view = ctx.public_config()
    changes = []
    for key in ctx.args.keys:
        parts = split_key(key, view)
        if _secret_path(parts):
            raise KeyProblem(f"'{key}' is a secret: use `bea secrets unset {key}`.")
        default = dig({parts[0]: _default_of(parts[0])}, parts)
        if default is UNSET:
            sec, setting = _declared(parts)
            if setting is None:
                raise KeyProblem(f"'{key}' has no default to go back to: edit it with `bea config edit`")
            default = setting.default
        changes.append((parts, default))
    report = apply_changes(ctx, changes)
    output.emit({**report, "reset": ctx.args.keys},
                lambda _: _report(report, "Back to default: " + ", ".join(ctx.args.keys)))
    return 0


def cmd_sections(ctx: Context) -> int:
    rows = [{"key": s.key, "label": s.label, "scope": s.scope, "toggleable": s.toggleable,
             "settings": len(s.settings), "blurb": s.blurb} for s in _sections().values()]
    output.emit(rows, lambda r: output.table(
        ("key", "name", "on/off switch", "settings", "what it is"),
        [(x["key"], x["label"], "yes" if x["toggleable"] else "", x["settings"], x["blurb"]) for x in r]))
    return 0


def cmd_describe(ctx: Context) -> int:
    sections = _sections()
    sec = sections.get(ctx.args.section)
    if sec is None:
        raise KeyProblem(f"no section '{ctx.args.section}': one of {', '.join(sections)}")
    view = ctx.public_config()
    block = (view.get(SKILLS) or {}).get(sec.key, {}) if sec.scope == SKILLS else view.get(sec.key, {})
    block = block or {}
    rows = []
    for s in sec.settings:
        if s.advanced and not ctx.args.all:
            continue
        current = block.get(s.key, s.default)
        if s.secret:
            current = "(set)" if current else "(not set)"
        rows.append({**s.describe(), "value": current})

    def draw(items):
        output.console.print(f"[bold]{sec.label}[/bold]  [dim]{sec.blurb}[/dim]")
        prefix = sec.key
        output.table(
            ("key", "value", "type", "what it does"),
            [(f"{prefix}.{x['key']}", x["value"], _kind(x), x["help"]) for x in items])
        if not ctx.args.all and any(s.advanced for s in sec.settings):
            output.info("Advanced knobs are hidden: add --all.")

    output.emit(rows, draw)
    return 0


def _kind(item: Dict[str, Any]) -> str:
    kind = item["type"]
    if item.get("options"):
        kind += ": " + "|".join(item["options"])
    if item.get("min") is not None or item.get("max") is not None:
        kind += f" [{item.get('min')}..{item.get('max')}]"
    if item.get("restart"):
        kind += " (restart)"
    return kind


def cmd_edit(ctx: Context) -> int:
    from src.core.paths import CONFIG_FILE

    if ctx.engine.running() and not ctx.args.force:
        raise KeyProblem("She is running: her next save would overwrite a hand edit. "
                         "Stop her first, or pass --force.")
    path = Path(CONFIG_FILE)
    if not path.exists():
        ctx.config().save_to_file()
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or (
        "notepad" if sys.platform == "win32" else "nano")
    subprocess.call([*shlex.split(editor), str(path)])
    return cmd_validate(ctx)


def cmd_validate(ctx: Context) -> int:
    from src.core.config import BrainConfig
    from src.core.config_write import plan_config

    config = BrainConfig()
    problems = []
    if config.load_error:
        problems.append(f"config.json could not be read: {config.load_error}")
    warnings: List[str] = []
    try:
        warnings = list(plan_config(config, {}).warnings)
    except Exception as e:  # noqa: BLE001 - reported, not raised
        problems.append(str(e))
    data = {"ok": not problems, "problems": problems, "warnings": warnings}

    def draw(d):
        for p in d["problems"]:
            output.fail(p)
        for w in d["warnings"]:
            output.warn(w)
        if d["ok"]:
            output.ok("config.json reads cleanly" + (" (with warnings)" if d["warnings"] else ""))

    output.emit(data, draw)
    return 0 if data["ok"] else 1


def register(sub) -> None:
    p = sub.add_parser("config", help="Read and change every setting",
                       description=(__doc__ or "").split("\n\n")[0])
    cs = p.add_subparsers(dest="action", metavar="ACTION", required=True)

    s = cs.add_parser("show", help="Show the settings, or one block or key")
    s.add_argument("key", nargs="?", help="a field, block or dotted key (e.g. telegram)")
    s.add_argument("--flat", action="store_true", help="every key on its own line")
    s.set_defaults(func=lambda c: cmd_flat(c) if c.args.flat and not c.args.key else cmd_show(c))

    g = cs.add_parser("get", help="Print one value, bare, for scripts")
    g.add_argument("key")
    g.set_defaults(func=cmd_get)

    st = cs.add_parser("set", help="Change one or more settings: KEY VALUE [KEY VALUE ...]")
    st.add_argument("assignments", nargs="+", metavar="KEY VALUE")
    st.set_defaults(func=cmd_set)

    u = cs.add_parser("unset", help="Put settings back to their default")
    u.add_argument("keys", nargs="+", metavar="KEY")
    u.set_defaults(func=cmd_unset)

    cs.add_parser("sections", help="The groups of settings the dashboard shows").set_defaults(
        func=cmd_sections)

    d = cs.add_parser("describe", help="Every setting of one section, with what it does")
    d.add_argument("section")
    d.add_argument("--all", action="store_true", help="include the advanced knobs")
    d.set_defaults(func=cmd_describe)

    e = cs.add_parser("edit", help="Open config.json in your editor, then check it")
    e.add_argument("--force", action="store_true", help="even while she is running")
    e.set_defaults(func=cmd_edit)

    cs.add_parser("validate", help="Check that config.json reads and makes sense").set_defaults(
        func=cmd_validate)
    cs.add_parser("path", help="Where config.json and .env are").set_defaults(func=cmd_path)
