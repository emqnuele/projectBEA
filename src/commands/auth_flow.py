"""`bea login`, `bea logout`, `bea whoami`: the dashboard's sign-in, from a terminal.

The password is asked hidden and never stored: what is kept is the session the
engine hands back, in a file only this user can read, as a browser keeps its
cookie. `bea --reset-password` still forgets the account entirely.
"""

import getpass
import sys
from typing import Optional

from src.commands import output
from src.commands.client import Engine, EngineError
from src.commands.context import Context

DEFAULT_USERNAME = "owner"


class AuthProblem(ValueError):
    pass


def _ask(prompt: str, default: str = "") -> str:
    shown = f"{prompt} [{default}]: " if default else f"{prompt}: "
    sys.stderr.write(shown)
    sys.stderr.flush()
    answer = sys.stdin.readline()
    if not answer:
        raise EOFError
    return answer.strip() or default


def _password(confirm: bool = False) -> str:
    password = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Again: ") != password:
        raise AuthProblem("the two passwords differ")
    return password


def interactive(engine: Engine, username: Optional[str] = None,
                password: Optional[str] = None) -> bool:
    """Signs in, or creates the account when there is none yet. True when signed in."""
    state = engine.session_state()
    if not state.get("auth_required"):
        return True
    if state.get("authenticated"):
        return True
    if state.get("ticket_required") and _open_with_ticket(engine):
        return True
    if state.get("setup_required"):
        output.warn("She has no owner account yet: creating it now.")
        code = ""
        if state.get("setup_code_required"):
            code = _ask("Setup code (printed in her console at start)")
        name = username or _ask("Username", DEFAULT_USERNAME)
        engine.create_owner(name, password or _password(confirm=True), code)
        output.ok(f"Account '{name}' created and signed in")
        return True
    name = username or _ask("Username", DEFAULT_USERNAME)
    try:
        engine.login(name, password or _password())
    except EngineError as e:
        raise AuthProblem(str(e)) from e
    output.ok(f"Signed in to {engine.url}")
    return True


def _open_with_ticket(engine: Engine) -> bool:
    """In as her icon goes in: whoever can write in her folder needs no password."""
    from src.commands import browser

    link = browser.link_to(engine.url)
    _, marked, ticket = link.partition("#open=")
    if not marked:
        return False
    engine.open_with(ticket)
    return True


def cmd_login(ctx: Context) -> int:
    engine = ctx.engine.require()
    password = sys.stdin.readline().rstrip("\r\n") if ctx.args.password_stdin else None
    if ctx.args.password_stdin and not ctx.args.username:
        raise AuthProblem("--password-stdin needs --username too")
    state = engine.session_state()
    if not state.get("auth_required"):
        output.ok("Sign-in is off on this engine: nothing to do.")
        return 0
    if state.get("authenticated") and not ctx.args.force:
        output.ok(f"Already signed in to {engine.url} as {state.get('username') or '?'}")
        return 0
    if state.get("authenticated"):
        # --force: a fresh session in place of the one this terminal holds
        engine.forget()
    interactive(engine, ctx.args.username, password)
    return 0


def cmd_logout(ctx: Context) -> int:
    engine = ctx.engine
    if engine.running():
        try:
            engine.logout()
        except EngineError:
            engine.forget()
    else:
        engine.forget()
    output.ok(f"Signed out of {engine.url}")
    return 0


def cmd_whoami(ctx: Context) -> int:
    engine = ctx.engine.require()
    state = engine.session_state()
    data = {"url": engine.url, **state}

    def draw(d):
        if not d.get("auth_required"):
            output.ok(f"{d['url']}: sign-in is off, every command goes through")
        elif d.get("authenticated"):
            output.ok(f"{d['url']}: signed in as {d.get('username')}")
        else:
            output.warn(f"{d['url']}: not signed in (run `bea login`)")

    output.emit(data, draw)
    return 0 if state.get("authenticated") else 1


def register(sub) -> None:
    lo = sub.add_parser("login", help="Sign in to the running engine (or create the account)")
    lo.add_argument("--username", "-u")
    lo.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
    lo.add_argument("--force", action="store_true", help="sign in again even if already in")
    lo.set_defaults(func=cmd_login)
    sub.add_parser("logout", help="Forget this terminal's session").set_defaults(func=cmd_logout)
    sub.add_parser("whoami", help="Am I signed in, and as whom").set_defaults(func=cmd_whoami)
