"""What she remembers: the people, the roster, her own lore, and recall.

Read and written: everything she notes down on her own can be corrected or
taken back from the dashboard. The edits themselves live in
`src/core/memory/curation.py`; this file only maps them onto HTTP.
"""

from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.core.brain import AIVtuberBrain
from src.core.memory import curation, models
from src.core.timeline import timezone_of
from src.utils.logger import get_logger
from src.web.deps import get_brain

logger = get_logger("bea.web.memory")

router = APIRouter(tags=["memory"])


def counts(brain: AIVtuberBrain) -> Dict[str, Any]:
    """How much she is holding, for the home screen and the memory screen."""
    memory = brain.memory
    try:
        return {
            # counted, not loaded: every card and tally row costs queries of its own
            "people": memory.people.count(),
            "roster": memory.roster.count(),
            "memories": memory.rag.count() if memory.rag else 0,
            "hot_facts": len(memory.hot.active()),
            "self_facts": len(memory.selflore.facts()),
            "rag_ready": memory.rag is not None,
        }
    except Exception as e:
        logger.warning(f"Memory counts unavailable: {e}")
        return {"people": 0, "roster": 0, "memories": 0, "hot_facts": 0,
                "self_facts": 0, "rag_ready": False}


@router.post("/memory/save")
async def save_memory(brain: AIVtuberBrain = Depends(get_brain)):
    if not brain.memory_skill:
        raise HTTPException(status_code=400, detail="Memory skill not initialized")

    if brain.memory_skill.save_current_session():
        return {"status": "success", "message": "Memory saving triggered."}
    else:
        return {"status": "error", "message": "Could not save memory (Skill disabled or empty session)."}


@router.get("/memory/overview")
def memory_overview(brain: AIVtuberBrain = Depends(get_brain)):
    return counts(brain)


def _plain(rows: List[Dict[str, Any]]) -> JSONResponse:
    """Rows of plain values, sent as they are: on hundreds, checking each took most of the time."""
    return JSONResponse(rows)


@contextmanager
def answered():
    """The curation's refusals, as the status codes they mean."""
    try:
        yield
    except curation.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/memory/people")
def memory_people(brain: AIVtuberBrain = Depends(get_brain)):
    return _plain([curation.person_summary(card) for card in brain.memory.people.all()])


class MergePeople(BaseModel):
    # the card that stays, and the ones folded into it
    into: str
    others: List[str] = Field(default_factory=list)
    # extra names the person goes by, kept as aliases on the card
    aliases: List[str] = Field(default_factory=list)


@router.post("/memory/people/merge")
def memory_people_merge(body: MergePeople, brain: AIVtuberBrain = Depends(get_brain)):
    """The owner says these cards are one person: fold them, keep every name."""
    from src.core.skills.social.people import merge_cards, unite

    people = brain.memory.people
    survivor = people.get(body.into)
    if survivor is None:
        raise HTTPException(status_code=404, detail="No such person")
    for other in body.others:
        loser = people.get(other)
        if loser is None or loser.person_id == survivor.person_id:
            continue
        name = loser.primary_name
        survivor = merge_cards(people, survivor, loser) or survivor
        # a card's own name lives on the card, not on an account: keep it
        if name.lower() not in {n.lower() for n in survivor.display_names}:
            people.add_alias(survivor.person_id, name)
    survivor = unite(brain.memory.roster, people, survivor, body.aliases) or survivor
    card = people.get(survivor.person_id) or survivor
    return {"person_id": card.person_id, "name": card.primary_name, "names": card.display_names}


@router.get("/memory/roster")
def memory_roster(limit: int = 60, brain: AIVtuberBrain = Depends(get_brain)):
    entries = brain.memory.roster.all()[: max(1, min(limit, 500))]
    return _plain([
        {
            "identity": e.identity,
            "name": e.display_name,
            "platform": e.platform,
            "first_seen": e.first_seen,
            "last_seen": e.last_seen,
            "message_count": e.message_count,
            "session_count": e.session_count,
            "donation_total": e.donation_total,
            "promoted": e.promoted,
            "marked": e.marked_by_bea,
            "person_id": e.person_id,
        }
        for e in entries
    ])


@router.get("/memory/self")
def memory_self(brain: AIVtuberBrain = Depends(get_brain)):
    return curation.self_snapshot(brain.memory)


@router.get("/memory/search")
def memory_search(q: str, k: int = 8, brain: AIVtuberBrain = Depends(get_brain)):
    """Semantic recall, split the way she reads it: facts apart from her own lines."""
    if brain.memory.rag is None:
        raise HTTPException(status_code=400, detail="Recall needs the memory skill enabled")
    query = (q or "").strip()
    if not query:
        return {"facts": [], "hers": []}

    def shape(recollections) -> List[Dict[str, Any]]:
        return [
            {
                "text": r.text, "who": r.who, "source": r.source,
                "similarity": round(r.similarity, 4),
                "created_at": r.created_at, "scope": r.scope, "scope_key": r.scope_key,
                "id": r.id,
            }
            for r in recollections
        ]

    facts, hers = brain.memory.rag.recall_split(query, k=max(1, min(k, 30)))
    return {"facts": shape(facts), "hers": shape(hers)}


BROWSABLE_SCOPES = ("diary", "conversation", "person", "note", "moment", "event", "matter")


@router.get("/memory/browse")
def memory_browse(scope: str = "diary", limit: int = 20,
                  brain: AIVtuberBrain = Depends(get_brain)):
    """The latest entries of one scope, newest first, without a semantic query.

    `diary` is one page per session, `conversation` one recap per thread,
    `person` one note per person met, `note` what she wrote down on purpose. Recall finds "what was said about x";
    this is "what is written down at all".
    """
    if brain.memory.rag is None:
        raise HTTPException(status_code=400, detail="Browsing needs the memory skill enabled")
    if scope not in BROWSABLE_SCOPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown scope '{scope}': expected one of {', '.join(BROWSABLE_SCOPES)}",
        )
    return [
        {
            "text": r.text, "who": r.who, "source": r.source, "id": r.id,
            "created_at": r.created_at, "scope": r.scope, "scope_key": r.scope_key,
        }
        for r in brain.memory.rag.browse(scope, limit=limit)
    ]


# --- one person ---------------------------------------------------------------


class PersonUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    attitude: Optional[str] = Field(default=None, max_length=500)
    reason: Optional[str] = Field(default=None, max_length=300)
    warmth: Optional[float] = Field(default=None, ge=-1.0, le=1.0)


class TextBody(BaseModel):
    text: str = Field(..., max_length=4000)


@router.get("/memory/people/{person_id}")
def memory_person(person_id: str, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        return curation.person_detail(brain.memory, person_id)


@router.patch("/memory/people/{person_id}")
def update_person(person_id: str, body: PersonUpdate, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.update_person(brain.memory, person_id, **body.model_dump())
        return curation.person_detail(brain.memory, person_id)


@router.delete("/memory/people/{person_id}")
def delete_person(person_id: str, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_person(brain.memory, person_id)
    return {"status": "success"}


@router.post("/memory/people/{person_id}/facts")
def add_person_fact(person_id: str, body: TextBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.add_person_fact(brain.memory, person_id, body.text)
        return curation.person_detail(brain.memory, person_id)


@router.patch("/memory/people/{person_id}/facts/{fact_id}")
def edit_person_fact(person_id: str, fact_id: int, body: TextBody,
                     brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.edit_person_fact(brain.memory, person_id, fact_id, body.text)
        return curation.person_detail(brain.memory, person_id)


class EndedBody(BaseModel):
    ended: bool


@router.put("/memory/people/{person_id}/facts/{fact_id}/ended")
def end_person_fact(person_id: str, fact_id: int, body: EndedBody,
                    brain: AIVtuberBrain = Depends(get_brain)):
    """What stopped being true moves to the past, and back."""
    with answered():
        curation.end_person_fact(brain.memory, person_id, fact_id, body.ended)
        return curation.person_detail(brain.memory, person_id)


@router.delete("/memory/people/{person_id}/facts/{fact_id}")
def delete_person_fact(person_id: str, fact_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_person_fact(brain.memory, person_id, fact_id)
        return curation.person_detail(brain.memory, person_id)


@router.delete("/memory/people/{person_id}/accounts")
def unlink_account(person_id: str, identity: str, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.unlink_account(brain.memory, person_id, identity)
        return curation.person_detail(brain.memory, person_id)


# --- the roster -----------------------------------------------------------------


class NoticedBody(BaseModel):
    identity: str = Field(..., max_length=300)
    noticed: bool


class IdentityBody(BaseModel):
    identity: str = Field(..., max_length=300)


@router.post("/memory/roster/noticed")
def roster_noticed(body: NoticedBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.set_noticed(brain.memory, body.identity, body.noticed)
    return {"status": "success"}


@router.post("/memory/roster/forget")
def roster_forget(body: IdentityBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        forgotten = curation.forget_account(brain.memory, body.identity)
    return {"status": "success", "memories": forgotten}


# --- the notebook: every long-term memory, one row at a time -------------------


class MemoryEntry(BaseModel):
    scope: str = Field(..., max_length=20)
    text: str = Field(..., max_length=4000)
    who: str = Field(default="", max_length=120)


@router.get("/memory/entries")
def memory_entries(scope: str = "", q: str = "", source: str = "", limit: int = 50,
                   offset: int = 0, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        return curation.list_memories(brain.memory, scope=scope or None, q=q, source=source,
                                      limit=limit, offset=offset)


@router.post("/memory/entries")
def add_memory_entry(body: MemoryEntry, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        new_id = curation.add_memory(brain.memory, scope=body.scope, text=body.text, who=body.who)
    return {"status": "success" if new_id else "duplicate", "id": new_id}


@router.patch("/memory/entries/{memory_id}")
def edit_memory_entry(memory_id: int, body: TextBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        new_id = curation.edit_memory(brain.memory, memory_id, body.text)
    return {"status": "success", "id": new_id}


class StarBody(BaseModel):
    starred: bool


@router.put("/memory/entries/{memory_id}/star")
def star_memory_entry(memory_id: int, body: StarBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.star_memory(brain.memory, memory_id, body.starred)
    return {"status": "success"}


@router.delete("/memory/entries/{memory_id}")
def delete_memory_entry(memory_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_memory(brain.memory, memory_id)
    return {"status": "success"}


# --- herself ----------------------------------------------------------------------


class ProfileBody(BaseModel):
    key: str = Field(..., max_length=60)
    value: str = Field(default="", max_length=500)


class HotBody(BaseModel):
    text: str = Field(..., max_length=300)
    hours: float = Field(default=6.0, gt=0, le=24 * 30)


@router.post("/memory/self/facts")
def add_self_fact(body: TextBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.add_self_fact(brain.memory, body.text)
        return curation.self_snapshot(brain.memory)


@router.patch("/memory/self/facts/{fact_id}")
def edit_self_fact(fact_id: int, body: TextBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.edit_self_fact(brain.memory, fact_id, body.text)
        return curation.self_snapshot(brain.memory)


@router.delete("/memory/self/facts/{fact_id}")
def delete_self_fact(fact_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_self_fact(brain.memory, fact_id)
        return curation.self_snapshot(brain.memory)


@router.put("/memory/self/profile")
def set_self_profile(body: ProfileBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.set_profile(brain.memory, body.key, body.value)
        return curation.self_snapshot(brain.memory)


@router.delete("/memory/self/profile")
def delete_self_profile(key: str, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_profile(brain.memory, key)
        return curation.self_snapshot(brain.memory)


@router.post("/memory/self/hot")
def add_hot_fact(body: HotBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.add_hot_fact(brain.memory, body.text, body.hours)
        return curation.self_snapshot(brain.memory)


@router.delete("/memory/self/hot/{fact_id}")
def delete_hot_fact(fact_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_hot_fact(brain.memory, fact_id)
        return curation.self_snapshot(brain.memory)


# --- what she means to do -----------------------------------------------------------


class EventBody(BaseModel):
    what: str = Field(..., max_length=200)
    # epoch seconds, 0 for one with no day; an all day one starts at midnight
    starts_at: float = 0.0
    ends_at: float = 0.0
    all_day: bool = False
    when_text: str = Field(default="", max_length=80)
    place: str = Field(default="", max_length=120)
    people: List[str] = Field(default_factory=list, max_length=12)
    every_year: bool = False
    status: str = Field(default="", max_length=16)
    outcome: str = Field(default="", max_length=1000)


def _events(brain: AIVtuberBrain):
    return curation.list_events(brain.memory, timezone_of(brain.config))


@router.get("/memory/events")
def memory_events(brain: AIVtuberBrain = Depends(get_brain)):
    return _events(brain)


@router.post("/memory/events")
def add_event(body: EventBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.save_event(brain.memory, body.model_dump(), timezone=timezone_of(brain.config))
    return _events(brain)


@router.put("/memory/events/{event_id}")
def save_event(event_id: int, body: EventBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.save_event(brain.memory, body.model_dump(), event_id,
                            timezone=timezone_of(brain.config))
    return _events(brain)


@router.delete("/memory/events/{event_id}")
def delete_event(event_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_event(brain.memory, event_id)
    return _events(brain)


# --- the model that reads it all ----------------------------------------------------


class ModelBody(BaseModel):
    model: str = Field(..., max_length=200)


@router.get("/memory/model")
def memory_model(brain: AIVtuberBrain = Depends(get_brain)):
    """The models to choose between, which one she is on, and how a change is going."""
    block = brain.config.skills.get("memory") or {}
    return {"models": models.described(block.get("embedding_model") or "",
                                       block.get("embedding_cache_dir")),
            "job": brain.model_change.snapshot(),
            # her memories were read by another model than the one she is on: words only, for now
            "stale": brain.memory.rag is not None and brain.memory.rag.stale,
            "memories": brain.memory.rag.count() if brain.memory.rag is not None else 0,
            "available": brain.memory.rag is not None}


@router.post("/memory/model", status_code=202)
def change_memory_model(body: ModelBody, brain: AIVtuberBrain = Depends(get_brain)):
    if models.choice(body.model) is None:
        raise HTTPException(status_code=422, detail=f"Unknown model '{body.model}'")
    with answered():
        if not brain.change_memory_model(body.model):
            raise HTTPException(status_code=409, detail="A change is already going on")
    return memory_model(brain)


class AgendaBody(BaseModel):
    note: str = Field(..., max_length=300)
    due_ts: float
    person_id: str = Field(default="", max_length=64)
    conversation_key: str = Field(default="", max_length=200)
    repeat: str = Field(default="", max_length=16)


class AgendaUpdate(BaseModel):
    note: Optional[str] = Field(default=None, max_length=300)
    due_ts: Optional[float] = None
    done: Optional[bool] = None
    repeat: Optional[str] = Field(default=None, max_length=16)


@router.get("/memory/agenda")
def memory_agenda(brain: AIVtuberBrain = Depends(get_brain)):
    return curation.list_agenda(brain.memory)


@router.post("/memory/agenda")
def add_agenda(body: AgendaBody, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.add_agenda(brain.memory, body.note, body.due_ts, body.person_id,
                            body.conversation_key, body.repeat)
    return curation.list_agenda(brain.memory)


@router.patch("/memory/agenda/{item_id}")
def update_agenda(item_id: int, body: AgendaUpdate, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.update_agenda(brain.memory, item_id, **body.model_dump())
    return curation.list_agenda(brain.memory)


@router.delete("/memory/agenda/{item_id}")
def delete_agenda(item_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.delete_agenda(brain.memory, item_id)
    return curation.list_agenda(brain.memory)


# --- what is still open with people ------------------------------------------------


@router.get("/memory/matters")
def memory_matters(brain: AIVtuberBrain = Depends(get_brain)):
    return curation.list_matters(brain.memory)


@router.post("/memory/matters/{matter_id}/close")
def close_matter(matter_id: int, brain: AIVtuberBrain = Depends(get_brain)):
    with answered():
        curation.close_matter(brain.memory, matter_id)
    return curation.list_matters(brain.memory)


# --- what is in her head right now -------------------------------------------------


@router.get("/memory/window")
async def memory_window(brain: AIVtuberBrain = Depends(get_brain)):
    """The live context window, line by line, and the prose carried over from
    the last one. Async on purpose: it reads the window the event loop writes,
    from the loop itself, so it never sees one half-appended."""
    mind = getattr(brain, "consciousness", None)
    window = getattr(mind, "sliding_window", None)
    if mind is None or window is None:
        rows = brain.memory.window.load() if getattr(brain, "memory", None) else []
        return {"enabled": False, "rows": rows, "status": {}, "continuity": ""}
    status = mind.window_status()
    return {
        "enabled": True,
        "rows": window.to_rows(),
        "continuity": status.get("last_prose", ""),
        "status": {k: v for k, v in status.items() if k != "last_prose"},
    }
