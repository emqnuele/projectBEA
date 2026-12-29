from __future__ import annotations

import argparse
import dataclasses
import faulthandler
import os
import sys
import time
from typing import TYPE_CHECKING

from dotenv import load_dotenv

from src.utils.late import late
from src.utils.logger import get_logger

if TYPE_CHECKING:
    import asyncio

    from src.core import lifecycle
    from src.core.brain import AIVtuberBrain
    from src.core.config import BrainConfig
else:
    # half of what comes through here is a command that prints a line and leaves
    asyncio = late("asyncio")
    lifecycle = late("src.core.lifecycle")

logger = get_logger("bea")

# how long a thread may hold the gil while another waits for it
VOICE_SWITCH_INTERVAL_S = 0.001


def bootstrap() -> None:
    """The environment, before anything reads it. Idempotent.

    Every one of these used to sit between the imports, which made the file's
    behaviour depend on its import order — and made tidying the imports a
    silent regression rather than a mistake anyone would catch.
    """
    # the local embedding model runs in a subprocess; silence the noisy fork warning
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    # windows without developer mode cannot make symlinks, so the hub caches by
    # copying — which works, and which it explains in nine lines about enabling
    # developer mode on every single start. `setdefault`: someone who wants to
    # see it sets it to 0.
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    # onnx and accelerate size their pools once, at first use: after that this
    # is a comment. Set for the cores that exist, unless the owner opted out.
    from src.core.perf import perf_enabled, physical_cores

    if perf_enabled():
        threads = str(physical_cores())
        os.environ.setdefault("OMP_NUM_THREADS", threads)
        os.environ.setdefault("MKL_NUM_THREADS", threads)
        # the thread feeding her voice waits this long for the gil after every write: at the default
        # 5 ms a busy engine left it behind the speaker and the room heard her crackle
        sys.setswitchinterval(VOICE_SWITCH_INTERVAL_S)
    # segfaults and access violations get a traceback instead of a silent exit
    faulthandler.enable()
    from src.core import secrets as secret_store

    secret_store.remember_outside(os.environ)
    # a plain start keeps searching upward for `.env`, as it always has
    if os.getenv("BEA_ENV_FILE"):
        load_dotenv(os.environ["BEA_ENV_FILE"])
    else:
        load_dotenv()


def parse_args(argv=None):
    from src.modules.STT.providers import PROVIDERS as TRANSCRIBERS
    from src.modules.tts.providers import PROVIDERS as VOICE_PROVIDERS

    parser = argparse.ArgumentParser(
        description="ProjectBEA - AI Persona Engine",
        epilog="Everything else (settings, skills, keys, memory, chat, logs...) is a command: "
               "run `bea help` for the list.")

    parser.add_argument("--setup", action="store_true",
                        help="Interactive first-run setup: writes .env and config.json")
    parser.add_argument("--doctor", action="store_true",
                        help="Check this machine: keys, voice, ears, body, and what to fix")
    parser.add_argument("--update", action="store_true",
                        help="Pull the new version without overwriting your prompts or your config")
    parser.add_argument("--no-rebuild", action="store_true",
                        help="With --update: skip `uv sync` and the dashboard")
    parser.add_argument("--install-node", action="store_true",
                        help="Install the dashboard and the discord bot")
    parser.add_argument("--web", action="store_true", help="Start Web Interface (FastAPI + React)")
    parser.add_argument("--open", action="store_true", dest="open_browser",
                        help="With --web: open the dashboard in the browser once she is up, or "
                             "right away if she is already running")
    parser.add_argument("--install-launcher", action="store_true",
                        help="Put her icon on this computer, and the `bea` command on its PATH")
    parser.add_argument("--reset-password", action="store_true",
                        help="Forget the dashboard account and sign every browser out")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address for the web interface (default: loopback only)")
    parser.add_argument("--port", type=int, default=8000, help="Port for the web interface")
    parser.add_argument("--no-tui", action="store_true",
                        help="Plain log lines instead of the console screen (also: BEA_NO_TUI=1)")

    # core config
    parser.add_argument("--system-file", dest="system_prompt_path", metavar="SYSTEM_FILE", default=None,
                        help="Path to system prompt file")
    parser.add_argument("--png-dir", default=None, help="Directory for avatar PNGs")

    # llm selection
    parser.add_argument("--llm-provider", choices=["openrouter", "openai", "groq", "google", "claude",
                                                   "openai_compat", "anthropic_compat", "local"],
                        default=None, help="LLM Provider to use")

    # openrouter
    parser.add_argument("--openrouter-key", default=None, help="OpenRouter API Key")
    parser.add_argument("--openrouter-model", default=None, help="OpenRouter Model (e.g. openai/gpt-4o-mini)")

    # openai
    parser.add_argument("--openai-key", default=None, help="OpenAI API Key")
    parser.add_argument("--openai-model", default=None, help="OpenAI Model")

    # groq
    parser.add_argument("--groq-key", default=None, help="Groq API Key")
    parser.add_argument("--groq-model", default=None, help="Groq Model")

    # google ai studio
    parser.add_argument("--google-key", default=None, help="Google AI Studio API Key")
    parser.add_argument("--google-model", default=None, help="Gemini Model")

    # claude (anthropic)
    parser.add_argument("--claude-key", default=None, help="Anthropic API Key")
    parser.add_argument("--claude-model", default=None, help="Claude Model")

    # generic openai-compatible endpoint
    parser.add_argument("--openai-compat-key", default=None, help="Custom Endpoint API Key (if any)")
    parser.add_argument("--openai-compat-base-url", default=None, help="Custom Endpoint Base URL")
    parser.add_argument("--openai-compat-model", default=None, help="Custom Endpoint Model")
    parser.add_argument("--openai-compat-api", choices=["chat", "responses"], default=None,
                        help="Custom Endpoint Protocol")

    # generic anthropic-compatible endpoint
    parser.add_argument("--anthropic-compat-key", default=None, help="Custom Endpoint API Key (if any)")
    parser.add_argument("--anthropic-compat-base-url", default=None, help="Custom Endpoint Base URL")
    parser.add_argument("--anthropic-compat-model", default=None, help="Custom Endpoint Model")

    # local models (ollama, lm studio)
    parser.add_argument("--local-key", default=None, help="Local Endpoint API Key (rarely needed)")
    parser.add_argument("--local-base-url", default=None, help="Local Endpoint Base URL")
    parser.add_argument("--local-model", default=None, help="Local Model")

    # stt
    parser.add_argument("--stt-provider", choices=list(TRANSCRIBERS), default=None, help="STT Provider")
    parser.add_argument("--stt-model", default=None, help="STT Model")
    parser.add_argument("--stt-compat-base-url", default=None, help="Custom STT Endpoint Base URL")
    parser.add_argument("--stt-compat-key", default=None, help="Custom STT Endpoint API Key")

    # obs
    parser.add_argument("--obs-host", default=None, help="OBS WebSocket host")
    parser.add_argument("--obs-port", type=int, default=None, help="OBS WebSocket port")
    parser.add_argument("--obs-password", default=None, help="OBS WebSocket password")
    parser.add_argument("--obs-avatar-source", default=None, required=False, help="OBS Source Name for Avatar")
    parser.add_argument("--obs-source-type", choices=["image", "media"], default=None, help="OBS Source Type")
    parser.add_argument("--obs-text-source", default=None, help="OBS Source Name for Text Bubble")

    # tts
    parser.add_argument("--tts-provider", choices=list(VOICE_PROVIDERS), default=None,
                        help="TTS Provider")
    parser.add_argument("--tts-voice", default=None, help="EdgeTTS Voice")
    # orpheus
    parser.add_argument("--orpheus-key", default=None, help="Orpheus API Key")
    parser.add_argument("--orpheus-endpoint", default=None, help="Orpheus Endpoint")
    parser.add_argument("--orpheus-voice", default=None, help="Orpheus Voice")
    # any openai-compatible speech server
    parser.add_argument("--tts-compat-base-url", default=None, help="Custom TTS Endpoint Base URL")
    parser.add_argument("--tts-compat-key", default=None, help="Custom TTS Endpoint API Key")
    parser.add_argument("--tts-compat-model", default=None, help="Custom TTS Model")
    parser.add_argument("--tts-compat-voice", default=None, help="Custom TTS Voice")

    # kokoro
    parser.add_argument("--kokoro-file", dest="kokoro_model", metavar="KOKORO_FILE", default=None,
                        help="Kokoro Model File")
    parser.add_argument("--kokoro-voices", dest="kokoro_voices_file", metavar="KOKORO_VOICES", default=None,
                        help="Kokoro Voices File")

    parser.add_argument("--device", dest="audio_device", metavar="NAME", default=None,
                        help="Audio output device, by name (empty: the system default)")
    parser.add_argument("--device-id", dest="audio_device_id", metavar="DEVICE_ID", type=int, default=None,
                        help="Audio output device, by position (used only without --device)")

    # text/typing
    parser.add_argument("--typing-delay", type=float, default=None, help="Typing animation delay")

    return parser.parse_args(argv)


def apply_cli_overrides(config: BrainConfig, args) -> None:
    """Only overrides where the flag was passed: CLI arg > config.json > default.

    A flag overrides the config field its `dest` names — which is why the four
    flags whose spelling diverges from their field carry an explicit `dest`.
    The pairing used to be a hand-written table of every flag, so renaming a
    field left the table still setting the old name on an object without it.
    """
    fields = {f.name for f in dataclasses.fields(config)}

    for name, value in sorted(vars(args).items()):
        # `is not None` and not truthiness: `--device-id 0` is the first audio
        # device and `--obs-password ''` is a password being cleared
        if value is None or name not in fields:
            continue
        setattr(config, name, value)
        logger.info(f"CLI override: {name} = {value}")


def _prepare_dashboard() -> None:
    """The pages, before anything heavy: serving her without them shows nothing."""
    from src.setup import dashboard, node

    if dashboard.built() and (dashboard.current() or not dashboard.ours()):
        return
    logger.info("Getting the dashboard ready…")
    ok, why = node.install(node.named("dashboard"))
    if not ok:
        logger.error(f"The dashboard could not be installed: {why}")


def _prepare_sign_in(config: BrainConfig, args) -> None:
    """Decides who may reach the web server, or refuses to start with the reason."""
    from src.web import security

    try:
        security.configure(security.prepare(config, args.host, args.port))
    except (security.StartupRefused, security.WeakPassword, security.WeakUsername) as e:
        logger.error(str(e))
        raise SystemExit(1) from e


# what each shutdown step may hold the exit for. The save talks to an LLM, so
# it gets the longer one; stopping the skills is local work that kills
# subprocesses, and that has to happen even when she is asked to leave now.
SAVE_GRACE = 30.0
STOP_GRACE = 10.0


async def run_to_completion(label: str, coro, grace: float) -> None:
    """Runs one shutdown step whether or not ctrl+c is cancelling us.

    ctrl+c cancels the task running `main`, and the cancellation lands on the
    first `await` of the shutdown. `except Exception` never caught it —
    CancelledError is not one — so every step after that await was skipped:
    the discord bot outlived the brain and sat on its port until the next start
    died on it. A step is shielded from that cancellation and bounded by its
    own deadline instead, so a second ctrl+c still gets her out.
    """
    from src.utils import aio

    task = asyncio.ensure_future(coro)
    deadline = time.monotonic() + grace
    while not task.done():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning(f"{label} did not finish in {grace:.0f}s; carrying on without it.")
            task.cancel()
            # let it unwind, or the loop closes on a pending task and says so
            try:
                await asyncio.wait({task}, timeout=1.0)
            except asyncio.CancelledError:
                pass
            return
        try:
            await aio.wait_for(asyncio.shield(task), remaining)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            continue
        except Exception:
            break
    error = None if task.cancelled() else task.exception()
    if error is not None:
        logger.error(f"{label} failed: {error}")


async def shutdown(brain: AIVtuberBrain) -> None:
    """Puts her down: everything she was told, then everything she was holding."""
    # save on ANY exit (clean stop, crash, ctrl+c): save_all_pending is
    # idempotent (guards on entry_exists), so a double call is harmless
    if brain.memory_skill and brain.memory_skill.enabled:
        logger.info("Saving pending memories...")
        await run_to_completion("Saving pending memories",
                                brain.memory_skill.save_all_pending(), SAVE_GRACE)
    await run_to_completion("Stopping the skills", brain.stop_skills(), STOP_GRACE)
    # last of the awaited steps: saving the memories above still talks to a model
    from src.modules.llm.base import close_sessions
    await run_to_completion("Closing the model connections", close_sessions(), STOP_GRACE)
    brain.shutdown()


async def main(args=None):
    args = args or parse_args()

    # 1. config — priority: CLI arg > config.json > dataclass default
    #
    # BrainConfig() loads config.json in __post_init__ (via load_from_file),
    # giving us: config.json values on top of dataclass defaults.
    # We then apply any explicitly-provided CLI args on top, so CLI always wins.
    from src.core.agent.registry import ModelPoolError, ModelRegistry
    from src.core.config import BrainConfig

    progress = lifecycle.current
    progress.reach("config")
    config = BrainConfig()
    apply_cli_overrides(config, args)

    # the discord bot calls back into the engine over HTTP: an untouched
    # `brain_api_url` follows this launch's --host/--port, a customized one wins.
    # In-memory only — nothing here reaches config.json.
    try:
        from src.core.skills.voice.transport import apply_cli_address
        apply_cli_address(config, args.host, args.port)
    except Exception as e:
        logger.debug(f"Could not derive the discord callback URL: {e}")

    # before any model loads: an unsafe way to serve her stops here, in seconds
    if args.web:
        _prepare_sign_in(config, args)
        await asyncio.to_thread(_prepare_dashboard)
        if getattr(args, "open_browser", False):
            from src.commands import browser
            progress.on_ready(lambda url: browser.open_her(url or f"http://{args.host}:{args.port}"))
    else:
        # nothing will serve her, and no child process should inherit it
        for name in ("BEA_OWNER_USERNAME", "BEA_OWNER_PASSWORD", "BEA_OWNER_PASSWORD_FILE"):
            os.environ.pop(name, None)

    # 2. modules
    #
    # each of these says what it is about to do rather than what it has done:
    # a local transcriber is seconds of loading and, on a fresh machine, a few
    # hundred megabytes of download — and a start that prints nothing until
    # afterwards is a start nobody can tell from a hang

    # stt
    progress.reach("ears")
    logger.info("Loading her ears…")
    from src.modules.STT.factory import build_stt
    stt = build_stt(config)

    # llm: one pool per role, so a provider outage does not silence her and the
    # dreamer never competes with the mind
    progress.reach("mind")
    logger.info("Wiring her mind…")
    registry = ModelRegistry(config)
    try:
        registry.get("mind")
    except ModelPoolError as e:
        # with the dashboard she starts anyway: that is where the key is pasted
        if not args.web:
            logger.error(f"{e} `bea setup` asks for one, and so does the dashboard: `bea --web`.")
            progress.fail(str(e))
            return
        logger.warning("She has no model to think with yet: the dashboard asks for a key.")

    # tts
    progress.reach("voice")
    logger.info("Loading her voice…")
    from src.modules.tts.factory import build_tts
    tts = build_tts(config)

    # obs
    from src.modules.obs.obs_websocket import OBSController
    obs = OBSController(
        host=config.obs_host,
        port=config.obs_port,
        password=config.obs_password,
        source_name=config.obs_avatar_source,
        timeout=config.obs_timeout,
    )

    # 3. Brain
    progress.reach("body")
    from src.core.brain import AIVtuberBrain
    brain = AIVtuberBrain(config, registry, tts, stt, obs)
    progress.attach(brain)

    # shutdown runs on the server's way down (see run_server's lifespan) and
    # again here as the fallback for the paths without one. The flag keeps the
    # second run from saving the memories twice and stopping stopped skills.
    shutdown_done = False

    async def shutdown_once():
        nonlocal shutdown_done
        if shutdown_done:
            return
        shutdown_done = True
        progress.closing()
        await shutdown(brain)

    try:
        brain.initialize()
        await brain.start_skills()

        if args.web:
            from src.web.server import run_server
            progress.reach("server")
            logger.info(f"Starting Web Interface at http://{args.host}:{args.port}")
            await run_server(brain, host=args.host, port=args.port,
                             on_shutdown=shutdown_once)
        elif getattr(args, "attended", False):
            # the console screen has the keyboard: she is written to there, not on stdin
            stop = asyncio.Event()
            progress.on_stop(stop.set)
            progress.ready()
            await stop.wait()
        else:
            await brain.run_loop()

    except KeyboardInterrupt:
        logger.info("Stopping...")
    finally:
        await shutdown_once()


def run(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # `bea config ...`, `bea status`, `bea web`...: a first word naming a command
    # is the command line's, and only the flags start her from here
    from src.commands import first_word
    from src.commands import main as command_main

    if first_word(argv) is not None:
        raise SystemExit(command_main(argv))
    # before parse_args: --doctor and --setup build a BrainConfig, whose secrets
    # default off the environment `.env` carries
    bootstrap()
    args = parse_args(argv)
    # the wizard runs before anything heavy is imported: it exists precisely
    # for the case where config.json and .env do not exist yet
    if args.setup:
        from src.setup import run_setup
        raise SystemExit(run_setup())
    # same reason: it exists for the case where something below is broken
    if args.doctor:
        from src.core.config import BrainConfig
        from src.setup.doctor import run_doctor
        # a check ought to test what it was asked to test: `--tts-provider
        # kokoro` on the command line must not diagnose the default instead
        config = BrainConfig()
        apply_cli_overrides(config, args)
        raise SystemExit(run_doctor(config=config))
    # no engine needed to run npm, and this is what people without `make` reach
    # for when the dashboard or the discord bot was never installed
    if args.install_node:
        from src.setup.node import install_all
        raise SystemExit(install_all())
    if args.install_launcher:
        from src.setup import launcher
        icons = launcher.install()
        for icon in icons:
            print(f"Her icon: {icon}")
        raise SystemExit(0 if launcher.script_path().is_file() else 1)
    # works while she is running too: the live server re-reads the sign-in files
    if args.reset_password:
        from src.web import security
        existed = security.reset_owner()
        print("The dashboard account is forgotten and every browser is signed out."
              if existed else "No dashboard account was set.")
        print("Open the dashboard to create a new one; if she is exposed, restart her first "
              "to get a setup code.")
        raise SystemExit(0)
    # and again: an update exists to repair the tree everything below is
    # imported from, so it must not import any of it
    if args.update:
        from src.core.update.console import run_update
        raise SystemExit(run_update(rebuild=not args.no_rebuild))
    from src.setup import launcher
    in_the_app = args.web and launcher.inside_the_app()
    if args.web and args.open_browser and not in_the_app:
        from src.commands import browser
        if browser.open_if_running():
            raise SystemExit(0)
        # whoever clicks an icon has no use for a port number, and cannot give another one
        args.port = browser.free_port(args.host, args.port)
    # started from her icon there is a window somebody has to understand; a person at a
    # terminal gets the console screen; a pipe, a container or `--no-tui` gets the log
    # lines it always had
    from src.tui import wanted
    code = 0
    if in_the_app:
        from src import desktop
        code = desktop.run(args, main)
    elif launcher.started_by_it() and args.open_browser:
        from src.tui.quiet import run_quietly
        code = run_quietly(args, main)
    elif wanted(args):
        from src.tui import run_tui
        code = run_tui(args, main)
    else:
        try:
            asyncio.run(main(args))
        except KeyboardInterrupt:
            # ctrl+c is how this program is meant to be stopped, and a stack trace
            # is not what "stop" should print
            pass
        if lifecycle.current.error:
            code = 1
    if lifecycle.current.restarting:
        _start_again(argv)
    raise SystemExit(code)


def _start_again(argv) -> None:
    """Hands the start to whoever can do it: the launcher waiting for this, or a new process."""
    from src.setup import launcher

    if launcher.started_by_it():
        raise SystemExit(launcher.RESTART)
    command = launcher.restart_command(argv)
    if command is None:
        raise SystemExit(0)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(command[0], command)


if __name__ == "__main__":
    run()
