"""What the console screen shows about her, read in one go off the screen's thread.

Every read is defensive: the engine runs on another thread and may be halfway
through a reload, and a status panel that throws is worse than one that says
"unknown" for a second.
"""

import ipaddress
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import psutil

# a bind on every interface is reached here through the loopback
_ANY = ("0.0.0.0", "::", "")


@dataclass
class Skill:
    name: str
    enabled: bool
    active: bool


@dataclass
class Snapshot:
    name: str = "Bea"
    version: str = ""
    speaking: bool = False
    sleeping: bool = False
    moving_memory: bool = False
    session_messages: int = 0
    session_title: str = ""
    provider: str = ""
    model: str = ""
    voice: str = ""
    ears: str = ""
    language: str = ""
    obs: bool = False
    skills: List[Skill] = field(default_factory=list)
    memory: Dict[str, Any] = field(default_factory=dict)
    cpu: float = 0.0
    ram_mb: float = 0.0
    setup_code: Optional[str] = None
    needs_account: bool = False
    # the dashboard's pages were never built: the address answers with an error
    frontend_missing: bool = False


def browse_url(url: Optional[str]) -> Optional[str]:
    """The address a browser on this machine opens: a bind on every interface is localhost."""
    if not url:
        return None
    scheme, _, rest = url.partition("://")
    host, _, port = rest.rpartition(":")
    host = host.strip("[]")
    if host in _ANY:
        host = "localhost"
    elif ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}:{port}"


def network_url(url: Optional[str]) -> Optional[str]:
    """For a bind on every interface: the address another device on the network uses."""
    if not url:
        return None
    scheme, _, rest = url.partition("://")
    host, _, port = rest.rpartition(":")
    if host.strip("[]") not in _ANY:
        return None
    try:
        for addresses in psutil.net_if_addrs().values():
            for address in addresses:
                try:
                    ip = ipaddress.ip_address(address.address)
                except ValueError:
                    continue
                if ip.version == 4 and ip.is_private and not ip.is_loopback:
                    return f"{scheme}://{ip}:{port}"
    except Exception:
        return None
    return None


def _model(config: Any) -> Tuple[str, str]:
    provider = str(getattr(config, "llm_provider", "") or "")
    return provider, str(getattr(config, f"{provider}_model", "") or "")


def _name(config: Any) -> str:
    persona = getattr(config, "persona", None)
    name = persona.get("name") if isinstance(persona, dict) else None
    return name if isinstance(name, str) and name.strip() else "Bea"


def _skills(brain: Any) -> List[Skill]:
    registry = getattr(brain, "skill_registry", None)
    if registry is None:
        return []
    out = []
    for skill in list(registry.toggleable()):
        name = getattr(skill, "skill_name", "")
        if name:
            out.append(Skill(name, bool(getattr(skill, "enabled", False)),
                             bool(getattr(skill, "active", False))))
    return sorted(out, key=lambda s: (not s.active, not s.enabled, s.name))


def _memory(brain: Any) -> Dict[str, Any]:
    try:
        from src.web.routers.memory import counts
        return counts(brain)
    except Exception:
        return {}


def _account() -> Tuple[Optional[str], bool]:
    try:
        from src.web import security
        gate = security.current()
        if not gate.policy.auth_required:
            return None, False
        return gate.setup_code, not gate.owner.exists()
    except Exception:
        return None, False


_process: Optional[psutil.Process] = None


def _usage() -> Tuple[float, float]:
    global _process
    try:
        if _process is None:
            _process = psutil.Process(os.getpid())
            _process.cpu_percent(None)  # the first reading is always 0: prime it
        return _process.cpu_percent(None), _process.memory_info().rss / (1024 * 1024)
    except Exception:
        return 0.0, 0.0


def collect(brain: Any, web: bool = False) -> Snapshot:
    snap = Snapshot()
    try:
        from src.core.update.version import current_version
        snap.version = current_version()
    except Exception:
        pass
    snap.cpu, snap.ram_mb = _usage()
    if web:
        snap.setup_code, snap.needs_account = _account()
        try:
            from src.web.deps import frontend_path
            snap.frontend_missing = not frontend_path.exists()
        except Exception:
            pass
    if brain is None:
        return snap
    config = getattr(brain, "config", None)
    if config is not None:
        snap.name = _name(config)
        snap.provider, snap.model = _model(config)
        snap.voice = str(getattr(config, "tts_provider", "") or "")
        snap.ears = str(getattr(config, "stt_provider", "") or "")
        snap.language = str(getattr(config, "language", "") or "")
    snap.speaking = bool(getattr(brain, "is_speaking", False))
    snap.moving_memory = getattr(brain, "moving_memory", False) is True
    snap.sleeping = bool(getattr(brain, "is_sleeping", False))
    snap.obs = bool(getattr(getattr(brain, "obs", None), "client", None))
    history = getattr(brain, "history_manager", None)
    if history is not None:
        try:
            snap.session_messages = len(history.history)
            snap.session_title = str(getattr(history, "title", "") or "")
        except Exception:
            pass
    try:
        snap.skills = _skills(brain)
    except Exception:
        pass  # changed under us mid-reload: next second's read has it
    snap.memory = _memory(brain)
    return snap


def uptime(since: Optional[float], now: Optional[float] = None) -> str:
    if since is None:
        return "-"
    seconds = int((now or time.time()) - since)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {seconds:02d}s"
    return f"{seconds}s"
