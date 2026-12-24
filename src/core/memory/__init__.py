from typing import TYPE_CHECKING

from src.utils.late import exports

if TYPE_CHECKING:
    from src.core.memory.db import Database
    from src.core.memory.plan import Objective, StreamPlan
    from src.core.memory.store import (
        Conversations,
        HotFact,
        HotFacts,
        MemoryStore,
        PeopleStore,
        PersonCard,
        RosterEntry,
        RosterStore,
        SelfLore,
        Sessions,
    )
else:
    __getattr__ = exports(__name__, {
        "Database": "src.core.memory.db",
        "Objective": "src.core.memory.plan",
        "StreamPlan": "src.core.memory.plan",
        **dict.fromkeys(("Conversations", "HotFact", "HotFacts", "MemoryStore", "PeopleStore",
                         "PersonCard", "RosterEntry", "RosterStore", "SelfLore", "Sessions"),
                        "src.core.memory.store"),
    })

__all__ = [
    "Database", "MemoryStore", "RosterStore", "RosterEntry", "PeopleStore", "PersonCard",
    "HotFacts", "HotFact", "SelfLore", "Conversations", "Sessions", "StreamPlan", "Objective",
]
