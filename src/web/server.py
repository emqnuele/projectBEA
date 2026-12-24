import asyncio
import signal
from contextlib import asynccontextmanager

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from src.core import lifecycle
from src.utils.logger import get_logger
from src.web import security
from src.web.app import app
from src.web.deps import set_brain
from src.web.security import accesslog

logger = get_logger("bea.web.server")

# how long uvicorn waits for open connections (the dashboard's event streams)
# before it stops waiting and goes on with the shutdown. There used to be no
# bound at all: ctrl+c with the dashboard open never got past "Waiting for
# connections to close" until the tab was closed by hand. Uvicorn takes this in
# whole seconds, so it is an int, not a float.
GRACEFUL_TIMEOUT = 5


def begin_shutdown(brain) -> None:
    """Starts the shutdown the moment the signal arrives, off the loop.

    Uvicorn drains its connections before it runs the lifespan shutdown, so
    anything that only stops there outlives the server by the whole graceful
    wait: the discord bot kept retrying a dead address, and the event streams
    held their connections open until they were force-cancelled. This drops
    all of them up front — the supervisor stands down, the bot is asked to
    leave, every stream returns on its own and a page playing her voice is
    closed — so the wait finds nothing left to wait for. Sync and best-effort: it runs in the signal handler and
    must never raise.
    """
    try:
        registry = getattr(brain, "skill_registry", None)
        voice = registry.get("voice:discord") if registry is not None else None
        if voice is not None:
            voice.begin_shutdown()
    except Exception as e:
        logger.debug(f"Early voice shutdown failed: {e}")
    try:
        expression = getattr(brain, "expression", None)
        if expression is not None:
            expression.browser.disconnect()
    except Exception as e:
        logger.debug(f"Early page voice close failed: {e}")
    try:
        brain.stage.close()
    except Exception as e:
        logger.debug(f"Early stage close failed: {e}")
    try:
        events = getattr(brain, "event_manager", None)
        if events is not None:
            events.close()
    except Exception as e:
        logger.debug(f"Early events close failed: {e}")


async def run_server(brain, host: str = "127.0.0.1", port: int = 8000,
                     on_shutdown=None, graceful_timeout: int = GRACEFUL_TIMEOUT):
    """Serves the dashboard + brain API.

    Binds to loopback by default. Who may reach her was decided before this by
    `security.prepare`; an app nobody configured asks for sign-in.

    `on_shutdown` runs while the server is shutting down rather than after it:
    the skills (the discord supervisor especially) have to go down together
    with the server, not once it has already gone.
    """
    set_brain(brain)
    security.current().announce(logger)

    from src.commands import runtime

    server = None

    async def announce_when_listening():
        # the lifespan starts before the socket is bound: a port already taken
        # fails after it, and must not have been called ready first
        while server is not None and not getattr(server, "started", True):
            if getattr(server, "should_exit", False):
                return
            await asyncio.sleep(0.05)
        lifecycle.current.ready(f"http://{host}:{port}")

    @asynccontextmanager
    async def lifespan(_app):
        # `bea status` and the other commands find her here, on whatever port
        runtime.announce(host, port)
        watcher = asyncio.create_task(announce_when_listening())
        try:
            yield
        finally:
            watcher.cancel()
            runtime.withdraw()
        if on_shutdown is not None:
            await on_shutdown()

    # the app object is shared (the tests stand doubles in behind it), so the
    # lifespan only lives for this serve and is put back afterwards
    previous = app.router.lifespan_context
    app.router.lifespan_context = lifespan
    try:
        # proxy headers are read by the security layer alone, from trusted proxies only
        its_own_logging = None if lifecycle.current.quiet else LOGGING_CONFIG
        config = uvicorn.Config(app, host=host, port=port, log_level="info",
                                proxy_headers=False, server_header=False,
                                timeout_graceful_shutdown=graceful_timeout,
                                log_config=its_own_logging)
        # after the config, which sets uvicorn's loggers up
        accesslog.install()
        server = uvicorn.Server(config)
        # uvicorn only runs the lifespan shutdown after it has drained its
        # connections: hook the signal itself so the bot and the streams go
        # down first and there is nothing left to drain
        original = getattr(server, "handle_exit", None)
        if original is not None:
            def handle_exit(sig, frame, _original=original):
                begin_shutdown(brain)
                _original(sig, frame)
            server.handle_exit = handle_exit
        # the console screen's quit key: the same way down as ctrl+c, a second one forcing it
        forget = lifecycle.current.on_stop(
            lambda: server.handle_exit(signal.SIGINT, None))
        try:
            await server.serve()
        finally:
            forget()
    finally:
        app.router.lifespan_context = previous
