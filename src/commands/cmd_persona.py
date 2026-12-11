"""`bea persona`: her name, pronouns, what she is for, and the soul she reads.

The soul is a long text, so it is edited where long text belongs: in your
editor (`bea persona soul --edit`), from a file, or piped in.
"""

import os
import shlex
import subprocess
import sys
import tempfile
from typing import Any, Dict

from src.commands import output
from src.commands.context import Context


class PersonaProblem(ValueError):
    pass


def _describe(ctx: Context) -> Dict[str, Any]:
    if ctx.live():
        return ctx.engine.get("/persona")
    from src.core.persona_store import describe

    return describe(ctx.config())


def _apply(ctx: Context, payload: Dict[str, Any]) -> bool:
    if ctx.live():
        ctx.engine.put("/persona", payload)
        return True
    from src.core.persona_store import PersonaRefused, apply

    config = ctx.config()
    try:
        apply(config, payload)
    except PersonaRefused as e:
        raise PersonaProblem(e.detail) from e
    ctx.save_config()
    return False


def cmd_show(ctx: Context) -> int:
    data = _describe(ctx)

    def draw(d):
        rows = [(k, v) for k, v in d.items() if k not in ("soul",)]
        output.pairs(rows, title="Persona")
        if ctx.args.soul:
            output.console.print()
            output.console.print(d.get("soul", ""), markup=False)
        else:
            output.info(f"Soul: {len(d.get('soul') or '')} characters "
                        "(print it with --soul, edit it with `bea persona soul --edit`).")

    output.emit(data, draw)
    return 0


def cmd_set(ctx: Context) -> int:
    payload: Dict[str, Any] = {}
    for key in ("name", "pronouns", "role"):
        value = getattr(ctx.args, key)
        if value is not None:
            payload[key] = value
    if ctx.args.trigger_words is not None:
        payload["trigger_words"] = ctx.args.trigger_words
    if not payload:
        raise PersonaProblem("nothing to change: pass --name, --pronouns, --role or --trigger-words")
    live = _apply(ctx, payload)
    output.ok("Persona saved" + (" (live)" if live else ""))
    if not live:
        ctx.offline_note()
    return 0


def _edit(text: str) -> str:
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or (
        "notepad" if sys.platform == "win32" else "nano")
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as handle:
        handle.write(text)
        path = handle.name
    try:
        code = subprocess.call([*shlex.split(editor), path])
        if code != 0:
            raise PersonaProblem(f"the editor exited with {code}: nothing saved")
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    finally:
        os.unlink(path)


def cmd_soul(ctx: Context) -> int:
    current = _describe(ctx).get("soul", "")
    if ctx.args.file:
        with open(ctx.args.file, encoding="utf-8") as handle:
            soul = handle.read()
    elif ctx.args.stdin:
        soul = sys.stdin.read()
    elif ctx.args.edit:
        soul = _edit(current)
    else:
        sys.stdout.write(current if current.endswith("\n") else current + "\n")
        return 0
    if soul == current:
        output.info("Unchanged.")
        return 0
    live = _apply(ctx, {"soul": soul})
    output.ok(f"Soul saved ({len(soul)} characters)" + (" (live)" if live else ""))
    return 0


def register(sub) -> None:
    p = sub.add_parser("persona", help="Her name, pronouns, role and soul")
    p.set_defaults(func=cmd_show, soul=False)
    cs = p.add_subparsers(dest="action", metavar="ACTION")
    s = cs.add_parser("show", help="Who she is")
    s.add_argument("--soul", action="store_true", help="print the whole soul too")
    s.set_defaults(func=cmd_show)
    st = cs.add_parser("set", help="Change name, pronouns, role or trigger words")
    st.add_argument("--name")
    st.add_argument("--pronouns", help="e.g. she/her")
    st.add_argument("--role", help="what she is there for, in one sentence")
    st.add_argument("--trigger-words", help="comma separated; empty works them out from the name")
    st.set_defaults(func=cmd_set)
    so = cs.add_parser("soul", help="Print the soul, or replace it")
    group = so.add_mutually_exclusive_group()
    group.add_argument("--edit", action="store_true", help="open it in your editor")
    group.add_argument("--file", help="replace it with this file")
    group.add_argument("--stdin", action="store_true", help="replace it with standard input")
    so.set_defaults(func=cmd_soul)
