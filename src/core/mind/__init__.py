from typing import TYPE_CHECKING

from src.utils.late import exports

if TYPE_CHECKING:
    from src.core.mind.routing import STAGE, channel_of, conversation_key, is_stage, platform_of
else:
    __getattr__ = exports(__name__, {
        "STAGE": "src.core.mind.routing",
        "channel_of": "src.core.mind.routing",
        "conversation_key": "src.core.mind.routing",
        "is_stage": "src.core.mind.routing",
        "platform_of": "src.core.mind.routing",
    })

__all__ = ["conversation_key", "is_stage", "channel_of", "platform_of", "STAGE"]
