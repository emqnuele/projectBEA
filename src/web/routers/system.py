"""Turning her off and on again, for somebody who never saw a terminal.

An update is on disk until she is started again, and "stop it with ctrl+c and
run `uv run bea --web`" is a dead end for whoever started her from an icon. A
stop asked here is the same stop as any other: what she learned is saved and
the skills go down before the process does.
"""

import asyncio
import os
import sys
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

from src.core import lifecycle
from src.setup import launcher
from src.utils.logger import get_logger

logger = get_logger("bea.web.system")

router = APIRouter(prefix="/system", tags=["system"])

# time for the answer to leave before the server that carries it goes down
GRACE_S = 0.3


def _in_a_container() -> bool:
    from src.core.update.runner import in_docker

    return in_docker()


def _can_restart() -> bool:
    if launcher.started_by_it():
        return True
    # a service manager starts her its own way, and is asked its own way
    return (_somebodys_computer()
            and launcher.restart_command(sys.argv[1:]) is not None)


@router.get("")
def what_can_be_done() -> Dict[str, Any]:
    return {"can_restart": _can_restart(), "can_stop": not _in_a_container(),
            # the desktop app is its own icon
            "has_icon": launcher.inside_the_app() or launcher.script_path().is_file(),
            "can_make_icon": _somebodys_computer() and not launcher.inside_the_app()}


def _somebodys_computer() -> bool:
    """Not a container, and not a server a service manager keeps up."""
    return not _in_a_container() and "INVOCATION_ID" not in os.environ


@router.post("/icon")
def make_an_icon() -> Dict[str, Any]:
    """Her icon, for an install from before she had one."""
    if not _somebodys_computer():
        raise HTTPException(status_code=409, detail="There is no desktop here to put an icon on.")
    made = launcher.install()
    if not made:
        raise HTTPException(status_code=500, detail="Her icon could not be made on this computer.")
    return {"where": len(made)}


async def _soon(ask) -> None:
    await asyncio.sleep(GRACE_S)
    ask()


_leaving: set = set()


def _ask(ask) -> None:
    task = asyncio.get_running_loop().create_task(_soon(ask))
    _leaving.add(task)
    task.add_done_callback(_leaving.discard)


@router.post("/restart", status_code=202)
async def restart() -> Dict[str, str]:
    if not _can_restart():
        raise HTTPException(status_code=409, detail="She cannot start herself again here: "
                                                    "restart her the way she was started.")
    logger.info("Restarting, as asked from the dashboard.")
    _ask(lifecycle.current.request_restart)
    return {"status": "restarting"}


@router.post("/stop", status_code=202)
async def stop() -> Dict[str, str]:
    if _in_a_container():
        raise HTTPException(status_code=409, detail="She is in a container: stop that instead.")
    logger.info("Stopping, as asked from the dashboard.")
    _ask(lifecycle.current.request_stop)
    return {"status": "stopping"}
