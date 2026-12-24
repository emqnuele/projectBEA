"""Starting her, and the one-off jobs: setup, doctor, update, install, version.

`bea web` and `bea start` are the old flags spelled as commands, handed to the
same entrypoint, so whatever `bea --web` shows (logs today, the TUI tomorrow)
`bea web` shows too. Every engine flag still works after them:
`bea web --port 9000`, `bea start --llm-provider groq`.
"""

import argparse
from typing import List

from src.commands import output
from src.commands.context import Context

# subcommands that are only another spelling of a legacy flag
PASSTHROUGH = {
    "start": [],
    "web": ["--web"],
    "setup": ["--setup"],
    "doctor": ["--doctor"],
    "update": ["--update"],
    "install-node": ["--install-node"],
    "reset-password": ["--reset-password"],
}

HELP = {
    "start": "Start her (no dashboard); any engine flag works, e.g. --llm-provider groq",
    "web": "Start her with the dashboard (same as `bea --web`); e.g. --port 9000",
    "setup": "First-run wizard: writes .env and config.json",
    "doctor": "Check this machine: keys, voice, ears, body, and what to fix",
    "update": "Pull the new version, keeping prompts and config (--no-rebuild to skip the build)",
    "install-node": "Install the dashboard and the discord bot (needs Node 20+)",
    "reset-password": "Forget the dashboard account and sign every browser out",
}


def run_passthrough(name: str, rest: List[str]) -> int:
    from src import cli

    argv = [*PASSTHROUGH[name], *rest]
    try:
        cli.run(argv)
    except SystemExit as e:
        return int(e.code or 0) if not isinstance(e.code, str) else 1
    return 0


def cmd_version(ctx: Context) -> int:
    from src.core.update.version import current_version

    data = {"version": current_version()}
    output.emit(data, lambda d: output.console.print(f"ProjectBEA {d['version']}"))
    return 0


def cmd_voices(ctx: Context) -> int:
    from src.core import language
    from src.modules.tts import providers as tts_providers

    rows = []
    for p in tts_providers.PROVIDERS.values():
        if ctx.args.provider and p.id != ctx.args.provider:
            continue
        for v in p.voices:
            if ctx.args.language and v not in tts_providers.voices_for(p, ctx.args.language):
                continue
            rows.append({"provider": p.id, "voice": v.id, "label": v.label, "language": v.language})

    def draw(items):
        output.table(("provider", "voice", "name", "language"),
                     [(x["provider"], x["voice"], x["label"], x["language"]) for x in items])
        output.info("Languages: " + ", ".join(code for code, _ in language.options()))
        output.info("Pick one with `bea config set tts_provider PROVIDER`, and its voice in "
                    "`<provider>_voice` (`tts_voice` for edge).")

    output.emit(rows, draw)
    return 0


def cmd_audio(ctx: Context) -> int:
    from src.core.expression.player import output_devices

    try:
        devices = output_devices()
    except Exception as e:  # noqa: BLE001 - no portaudio is an answer, not a crash
        output.fail(f"Could not list the audio devices: {e}")
        return 1
    output.emit(devices, lambda ds: (output.table(
        ("", "id", "name", "channels", "latency"),
        [("●" if d["default"] else "", d["id"], d["name"], d["channels"], f"{d['latency_ms']} ms")
         for d in ds]), output.info("Choose one with `bea config set audio_device \"NAME\"`.")))
    return 0


def register(sub) -> None:
    for name, text in HELP.items():
        p = sub.add_parser(name, help=text, add_help=False)
        p.add_argument("rest", nargs=argparse.REMAINDER)
    sub.add_parser("version", help="Which version this is").set_defaults(func=cmd_version)
    v = sub.add_parser("voices", help="The voices each engine offers")
    v.add_argument("--provider")
    v.add_argument("--language")
    v.set_defaults(func=cmd_voices)
    sub.add_parser("audio", help="Audio output devices on this machine").set_defaults(func=cmd_audio)
