"""Every router the app serves, in the order it registers them.

Order matters in one place only: the SPA catch-all in `app.py` answers every
GET registered after it, so it goes on last and everything here goes on first.
Between themselves these are independent — each owns its own paths.

The modules are imported, not their routers: binding `updates` to a router here
would shadow `src.web.routers.updates` for everyone who imports it by name.
"""

from typing import Tuple

from fastapi import APIRouter

from src.web.routers import (
    auth,
    chat,
    days,
    director,
    discord,
    donations,
    dreams,
    health,
    library,
    memory,
    minecraft,
    persona,
    plan,
    presets,
    probes,
    settings,
    stage,
    status,
    system,
    tuning,
    updates,
    usage,
    voice,
    welcome,
)

ALL: Tuple[APIRouter, ...] = (
    auth.router,
    settings.router,
    persona.router,
    chat.router,
    days.router,
    voice.router,
    discord.router,
    welcome.router,
    tuning.router,
    director.router,
    donations.router,
    status.router,
    system.router,
    plan.router,
    presets.router,
    minecraft.router,
    memory.router,
    dreams.router,
    probes.router,
    stage.router,
    library.router,
    updates.router,
    usage.router,
    health.router,
)

__all__ = ["ALL"]
