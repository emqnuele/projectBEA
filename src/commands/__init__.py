"""`bea <command>`: set up, control and inspect her from the command line.

Plain `bea` (and its flags: `bea --web`, `bea --setup`...) still starts her as it
always has; a first word that names a command comes here instead. Run `bea help`
for the list.
"""

import argparse
import logging
import sys
from typing import List, Optional

COMMANDS = frozenset({
    # starting and one-off jobs
    "start", "web", "setup", "doctor", "update", "install-node", "reset-password", "version",
    # settings
    "config", "secrets", "skills", "presets", "models", "persona", "voices", "audio",
    # while she runs
    "status", "open", "chat", "interrupt", "logs", "sessions", "plan", "dream", "usage",
    "context", "minecraft", "test", "memory",
    # sign-in
    "login", "logout", "whoami",
    "help",
})

# taken out wherever they appear, so `bea config show --json` and `bea --json config show` agree
GLOBAL_SWITCHES = ("--json", "--live", "--offline", "--verbose", "-v")
GLOBAL_VALUES = ("--url",)

EXIT_FAILED, EXIT_NOT_RUNNING, EXIT_NEEDS_LOGIN = 1, 3, 4


def is_command(word: str) -> bool:
    return word in COMMANDS


def first_word(argv: List[str]) -> Optional[str]:
    """The command `argv` names, looking past the global options, or None."""
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in GLOBAL_SWITCHES or arg.startswith("--url="):
            i += 1
        elif arg in GLOBAL_VALUES:
            i += 2
        else:
            return arg if is_command(arg) else None
    return None


def _pull_globals(argv: List[str]):
    flags = {"json": False, "live": False, "offline": False, "verbose": False, "url": None}
    rest: List[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            rest += argv[i:]
            break
        if arg in GLOBAL_SWITCHES:
            flags["verbose" if arg == "-v" else arg[2:]] = True
        elif arg in GLOBAL_VALUES and i + 1 < len(argv):
            flags[arg[2:]] = argv[i + 1]
            i += 1
        elif arg.startswith("--url="):
            flags["url"] = arg.split("=", 1)[1]
        else:
            rest.append(arg)
        i += 1
    return flags, rest


def build_parser() -> argparse.ArgumentParser:
    from src.commands import (
        auth_flow,
        cmd_config,
        cmd_live,
        cmd_memory,
        cmd_models,
        cmd_persona,
        cmd_secrets,
        cmd_skills,
        cmd_system,
    )

    parser = argparse.ArgumentParser(
        prog="bea",
        description="ProjectBEA from the command line. Every command works whether she is "
                    "running or not: running, changes go through her and apply at once; "
                    "stopped, they are written to config.json and .env for the next start.",
        epilog="Global options, anywhere on the line: --json (machine-readable output), "
               "--url URL (another engine), --live / --offline (force where a change goes), "
               "-v (her log lines too). Plain `bea` and `bea --web` start her as before.",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    for module in (cmd_system, cmd_config, cmd_secrets, cmd_skills, cmd_models, cmd_persona,
                   cmd_memory, cmd_live, auth_flow):
        module.register(sub)
    sub.add_parser("help", help="This list, or the help of one command").add_argument(
        "topic", nargs="*")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    from src.commands import cmd_system

    # the old flags in a new spelling: handed over untouched, before any parsing here
    if argv and argv[0] in cmd_system.PASSTHROUGH:
        return cmd_system.run_passthrough(argv[0], argv[1:])

    flags, argv = _pull_globals(argv)
    if argv and argv[0] in cmd_system.PASSTHROUGH:
        return cmd_system.run_passthrough(argv[0], argv[1:])

    from src import cli
    from src.utils import logger as logger_module

    cli.bootstrap()
    before = logger_module._override
    if not flags["verbose"]:
        # the commands' output is the point; the engine's commentary is not
        logger_module.quieten(logging.WARNING)
    try:
        return _run(argv, flags)
    finally:
        # one process, one command: but a caller that runs several (the tests,
        # a shell embedding this) must get its own log level back
        logger_module._override = before
        level = logger_module._level()
        for each in logger_module._loggers.values():
            logger_module._apply(each, level)


def _run(argv: List[str], flags) -> int:
    parser = build_parser()
    if not argv or argv[0] == "help":
        topic = argv[1:] if argv else []
        if topic:
            parser.parse_args([*topic, "--help"])
        parser.print_help()
        return 0

    args = parser.parse_args(argv)
    for key, value in flags.items():
        setattr(args, key, value)
    if args.live and args.offline:
        parser.error("--live and --offline cannot both be given")

    from src.commands import output
    from src.commands.client import EngineError, NeedsLogin, NotRunning
    from src.commands.context import Context

    output.set_json(args.json)
    func = getattr(args, "func", None)
    if func is None:
        parser.parse_args([argv[0], "--help"])
        return 0
    try:
        return int(func(Context(args)) or 0)
    except NotRunning as e:
        output.fail(str(e))
        return EXIT_NOT_RUNNING
    except NeedsLogin as e:
        output.fail(str(e))
        return EXIT_NEEDS_LOGIN
    except EngineError as e:
        output.fail(f"She refused: {e}" if e.status else str(e))
        return EXIT_FAILED
    except (ValueError, OSError) as e:
        output.fail(str(e))
        return EXIT_FAILED
    except KeyboardInterrupt:
        return 130
