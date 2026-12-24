from typing import TYPE_CHECKING

from src.utils.late import exports

if TYPE_CHECKING:
    from src.core.perception.bus import PerceptionBus
    from src.core.perception.types import Perception, PerceptionKind
else:
    __getattr__ = exports(__name__, {
        "PerceptionBus": "src.core.perception.bus",
        "Perception": "src.core.perception.types",
        "PerceptionKind": "src.core.perception.types",
    })

__all__ = ["Perception", "PerceptionKind", "PerceptionBus"]
