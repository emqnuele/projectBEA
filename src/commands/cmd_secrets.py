"""`bea secrets`: the API keys and tokens, which live in `.env` and nowhere else.

A secret is never printed back, only whether it is set and where from. Typing
one without a value asks for it hidden, so it stays out of the shell history.
"""

import getpass
import sys
from typing import Dict, Optional

from src.commands import output
from src.commands.context import Context


class SecretProblem(ValueError):
    pass


def _resolve(name: str) -> str:
    """A config path (`groq_key`, `telegram.token`) or its variable (`GROQ_API_KEY`)."""
    from src.core.config import SECRET_ENV_VARS

    if name in SECRET_ENV_VARS:
        return name
    if name.startswith("skills.") and name[7:] in SECRET_ENV_VARS:
        return name[7:]
    by_env = {env.lower(): path for path, env in SECRET_ENV_VARS.items()}
    path = by_env.get(name.lower())
    if path:
        return path
    known = ", ".join(sorted(SECRET_ENV_VARS))
    raise SecretProblem(f"'{name}' is not a secret she reads. Known: {known}")


def _state(ctx: Context) -> Dict[str, bool]:
    if ctx.live():
        return ctx.engine.get("/secrets")
    config = ctx.config()
    from src.core.config import SECRET_SKILL_FIELDS

    state = {key: bool(getattr(config, key, None)) for key in config.SECRET_KEYS}
    for skill, field in SECRET_SKILL_FIELDS:
        state[f"{skill}.{field}"] = bool((config.skills.get(skill) or {}).get(field))
    return state


def cmd_list(ctx: Context) -> int:
    from src.core import secrets as secret_store
    from src.core.config import SECRET_ENV_VARS

    state = _state(ctx)
    rows = [{"name": path, "env": env, "set": bool(state.get(path)),
             "from_environment": secret_store.set_outside(path)}
            for path, env in SECRET_ENV_VARS.items()]

    def draw(items):
        output.table(("name", "variable in .env", "set"),
                     [(x["name"], x["env"], output.mark("[green]✓ set[/green]" if x["set"] else "[dim]-[/dim]"))
                      for x in items])
        output.info("Set one with `bea secrets set NAME` (asked hidden).")

    output.emit(rows, draw)
    return 0


def _write(ctx: Context, path: str, value: str) -> bool:
    """True when it went through the running engine."""
    from src.core import secrets as secret_store

    if ctx.live():
        skill, _, field = path.rpartition(".")
        if skill and _declared(skill, field):
            ctx.engine.post(f"/settings/{skill}", {field: value})
        elif skill:
            ctx.engine.post("/config", {"config": {"skills": {skill: {field: value}}}})
        else:
            ctx.engine.post("/config", {"config": {field: value}})
        return True
    secret_store.persist({path: value})
    return False


def _declared(skill: str, field: str) -> bool:
    from src.core.settings_schema import SECTIONS

    return any(sec.key == skill and sec.get(field) is not None for sec in SECTIONS)


def _ask(path: str, given: Optional[str], from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    if given is not None:
        return given
    if not sys.stdin.isatty():
        raise SecretProblem("no value given: pass it, or use --stdin")
    value = getpass.getpass(f"{path}: ")
    if not value:
        raise SecretProblem("nothing typed, nothing changed")
    return value


def cmd_set(ctx: Context) -> int:
    from src.core import secrets as secret_store

    path = _resolve(ctx.args.name)
    value = _ask(path, ctx.args.value, ctx.args.stdin)
    live = _write(ctx, path, value)
    output.ok(f"{path} saved to .env" + (" and applied live" if live else ""))
    if secret_store.set_outside(path):
        output.warn(f"{secret_store.env_var(path)} is also set in your environment, which wins at start.")
    if not live:
        output.info("It takes effect the next time she starts.")
    return 0


def cmd_unset(ctx: Context) -> int:
    path = _resolve(ctx.args.name)
    live = _write(ctx, path, "")
    output.ok(f"{path} removed from .env" + (" and from the running engine" if live else ""))
    return 0


def register(sub) -> None:
    p = sub.add_parser("secrets", help="API keys and tokens (kept in .env, never printed)")
    cs = p.add_subparsers(dest="action", metavar="ACTION", required=True)
    cs.add_parser("list", help="Which secrets are set").set_defaults(func=cmd_list)
    s = cs.add_parser("set", help="Store a secret (asked hidden when no value is given)")
    s.add_argument("name", help="e.g. groq_key, telegram.token or GROQ_API_KEY")
    s.add_argument("value", nargs="?", help="better left out: it would stay in your shell history")
    s.add_argument("--stdin", action="store_true", help="read the value from standard input")
    s.set_defaults(func=cmd_set)
    u = cs.add_parser("unset", help="Forget a secret")
    u.add_argument("name")
    u.set_defaults(func=cmd_unset)
