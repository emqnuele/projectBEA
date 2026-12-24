from typing import TYPE_CHECKING

from src.utils.late import exports

if TYPE_CHECKING:
    from src.core.expression.humanizer import Chunk, TextHumanizer
    from src.core.expression.voice import Expression
else:
    # what only wants the names of the outlets does not want her whole voice
    __getattr__ = exports(__name__, {
        "Chunk": "src.core.expression.humanizer",
        "TextHumanizer": "src.core.expression.humanizer",
        "Expression": "src.core.expression.voice",
    })

__all__ = ["Expression", "TextHumanizer", "Chunk"]
