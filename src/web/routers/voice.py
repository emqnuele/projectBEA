"""What reaches her ears, and the sockets her voice leaves through: the bot's and a page's."""

import asyncio
import hmac
import json
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, List, Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field, field_validator

from src.core.brain import AIVtuberBrain
from src.core.skills import pictures
from src.core.skills.platform import quote_note
from src.utils.logger import get_logger
from src.web.deps import awake_brain, current_brain, get_brain

logger = get_logger("bea.web.voice")

router = APIRouter(tags=["voice"])


@contextmanager
def _saved(file: UploadFile, folder: str) -> Iterator[Path]:
    """the upload on disk for as long as the block runs, then removed."""
    directory = Path(folder)
    directory.mkdir(exist_ok=True)
    # named by a uuid, never by the client: a username or a filename is a path
    suffix = Path(file.filename or "").suffix[:8] or ".wav"
    path = directory / f"{uuid.uuid4().hex}{suffix}"
    try:
        with open(path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        yield path
    finally:
        path.unlink(missing_ok=True)


class DiscordPicture(BaseModel):
    url: str = Field(..., min_length=1, max_length=2000)
    name: str = Field(default="", max_length=200)


class DiscordChatRequest(BaseModel):
    username: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1, max_length=4000)
    channelId: str = "unknown"
    userId: Optional[str] = None
    messageId: Optional[str] = None
    isDm: bool = False
    whitelisted: bool = True
    mentioned: bool = False
    replyToBot: bool = False
    # a reply to, or a mention of, somebody who is not her
    toSomeoneElse: bool = False
    # what this message is a reply to, when it is one
    quotedAuthor: str = Field(default="", max_length=100)
    quotedText: str = Field(default="", max_length=4000)
    # pictures attached to the message, as links on discord's own cdn
    images: List[DiscordPicture] = Field(default_factory=list, max_length=4)

    @field_validator("message")
    @classmethod
    def strip_message(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("message cannot be empty or whitespace-only")
        return stripped


@router.websocket("/voice/ws")
async def voice_push_channel(ws: WebSocket):
    """The bot's audio link: her voice out, playback reports back.

    It carries her actual voice and can be reached over TCP, so it presents the
    same per-process token as the bot's own command API. The loop here does no
    thinking: it hands every report to the channel and keeps the socket alive.
    """
    voice = getattr(get_brain(), "skill_registry", None)
    voice = voice.get("voice:discord") if voice is not None else None
    channel = getattr(voice, "channel", None)
    expected = getattr(getattr(voice, "transport", None), "api_token", None)

    if channel is None or not expected:
        await ws.close(code=1011)
        return
    if not hmac.compare_digest(ws.headers.get("authorization", "").encode(),
                               f"Bearer {expected}".encode()):
        # the usual sender is a bot left over from a previous run: it holds the
        # token that process minted, and nothing on this one will take it
        logger.warning("Refused an unauthenticated connection to the voice channel "
                       "(a discord bot from an earlier run?)")
        await ws.close(code=1008)
        return

    await ws.accept()
    channel.attach(ws)
    try:
        while True:
            try:
                channel.on_message(json.loads(await ws.receive_text()))
            except json.JSONDecodeError:
                logger.debug("ignoring a malformed frame on the voice channel")
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"Voice channel closed: {e}")
    finally:
        channel.detach(ws)


@router.websocket("/companion/voice")
async def companion_voice(ws: WebSocket):
    """A dashboard page asking to be where she is heard: audio out, playback reports back.

    Attaching changes nothing; the page says `claim` once it can really play.
    """
    expression = getattr(current_brain(), "expression", None)
    if expression is None:
        await ws.close(code=1011)
        return

    voice = expression.browser
    await ws.accept()
    voice.attach(ws)
    try:
        while True:
            try:
                voice.on_message(ws, json.loads(await ws.receive_text()))
            except (ValueError, KeyError):
                # not json, or not text at all
                logger.debug("ignoring a malformed frame from a page")
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"Page voice socket closed: {e}")
    finally:
        voice.detach(ws)


class Listening(BaseModel):
    active: bool


@router.post("/companion/listening")
async def companion_listening(request: Listening, brain: AIVtuberBrain = Depends(get_brain)):
    """The owner is talking into the dashboard, so she can look like she hears it."""
    brain.expression.show_listening(request.active)
    return {"status": "success"}


@router.post("/audio")
async def upload_audio(
    file: UploadFile = File(...),
    client_id: Optional[str] = Form(None, max_length=64),
    brain: AIVtuberBrain = Depends(awake_brain),
):
    with _saved(file, "temp") as path:
        mood, message, transcript, line = await brain.generate_audio_response(str(path), client_id=client_id)

    return {
        "status": "success",
        "response": {
            "role": "assistant",
            "content": message,
            "mood": mood,
            "user_transcript": transcript,
            **line,
        }
    }


@router.post("/discord/chat")
async def discord_chat(request: DiscordChatRequest, brain: AIVtuberBrain = Depends(get_brain)):
    # the bot hands over every line it may read; in a server only the ones meant
    # for her go on: a mention, a reply to her, her name, or an answer to her
    called = request.mentioned or brain.discord_calls(request.message)
    if not (request.isDm or request.replyToBot or called or (
            not request.toSomeoneElse
            and brain.discord_follows(request.userId or request.username, request.channelId))):
        brain.discord_overheard(request.channelId)
        return {"status": "ignored"}

    logger.info(f"Discord Chat from {request.username}: {request.message}")

    # fetched here, before the perception exists: the links are signed and
    # expire, and the mind must never wait on the network mid-turn
    seen = []
    if request.images and brain.discord_sees():
        seen = pictures.attached(
            pictures.caption_for(request.username, "discord"),
            list(await asyncio.gather(*(pictures.fetch(i.url) for i in request.images))))

    # one mind: deposit a perception and return immediately. Bea answers on her
    # own via the discord tools (reply/send_message), not via a synchronous reply.
    brain.perceive_discord_text(
        request.message, request.username, request.channelId,
        message_id=request.messageId, user_id=request.userId, is_dm=request.isDm,
        whitelisted=request.whitelisted, mentions_self=called,
        reply_to_self=request.replyToBot, to_someone_else=request.toSomeoneElse,
        quoted=quote_note(request.quotedAuthor, request.quotedText, hers=request.replyToBot),
        pictures=seen,
    )
    return {"status": "perceived"}


@router.post("/discord/audio")
async def discord_audio_interaction(
    file: UploadFile = File(...),
    username: str = Form(...),
    user_id: Optional[str] = Form(default=None),
    whitelisted: bool = Form(default=True),
    listeners: Optional[int] = Form(default=None),
    ended_ms_ago: Optional[float] = Form(default=None),
    early_id: Optional[str] = Form(default=None, max_length=128),
    follows: Optional[str] = Form(default=None, max_length=128),
    brain: AIVtuberBrain = Depends(get_brain),
):
    """Speech from the call: transcribe it and hand it to the mind.

    The bot does not wait for audio here — whatever she decides to say is pushed
    into the call over /voice/ws, whenever she decides to say it.
    """
    try:
        with _saved(file, "temp_discord") as path:
            transcript = await brain.process_discord_interaction(
                str(path), username, user_id=user_id,
                whitelisted=whitelisted, listeners=listeners,
                ended_ms_ago=ended_ms_ago, early_id=early_id, follows=follows,
            )
        return {"status": "perceived", "transcript": transcript}
    except Exception as e:
        # the whole exception goes to the log, where it is useful; what comes
        # back over http is not the place for a stack of absolute paths and
        # driver internals
        logger.error(f"Discord Audio Error: {e}", exc_info=True)
        raise HTTPException(
            status_code=500, detail="Could not transcribe that. Check the engine log."
        ) from e


class PieceVerdict(BaseModel):
    id: str = Field(..., min_length=1, max_length=128)
    verdict: Literal["more", "end", "again", "drop"]


@router.post("/voice/early")
async def settle_turn_piece(verdict: PieceVerdict, brain: AIVtuberBrain = Depends(get_brain)):
    """The bot's verdict on a piece of a turn it sent before the turn was over."""
    voice: Any = brain.skill_registry.get("voice:discord") if brain.skill_registry else None
    pieces = getattr(voice, "pieces", None)
    if pieces is None:
        raise HTTPException(status_code=409, detail="No voice call to settle a turn in.")
    pieces.settle(verdict.id, verdict.verdict)
    return {"status": "settled"}


@router.post("/test/stt")
async def test_ears(file: UploadFile = File(...), brain: AIVtuberBrain = Depends(get_brain)):
    """What her ears make of a recording. She is not told about it."""
    if brain.stt is None:
        return {"ok": False, "transcript": "", "ms": 0, "error": "She has no transcriber."}
    with _saved(file, "temp") as path:
        started = time.perf_counter()
        transcript = await asyncio.to_thread(brain.stt.transcribe, str(path))
    status = getattr(brain.stt, "status", None)
    state = status() if status is not None else {}
    return {
        "ok": bool(transcript), "transcript": transcript,
        "ms": round((time.perf_counter() - started) * 1000),
        "provider": state.get("provider", ""),
        "error": "" if transcript else str(state.get("last_error") or "")[:300],
    }


@router.post("/voice/transcript")
async def buffer_voice_transcript(
    file: UploadFile = File(...),
    username: str = Form(...),
    user_id: Optional[str] = Form(default=None),
    whitelisted: bool = Form(default=True),
    listeners: Optional[int] = Form(default=None),
    early_id: Optional[str] = Form(default=None, max_length=128),
    follows: Optional[str] = Form(default=None, max_length=128),
    brain: AIVtuberBrain = Depends(get_brain),
):
    """
    Overheard speech: transcribes a short snippet and feeds it to the
    consciousness as a VOICE perception (steering), without waiting for a reply.
    Bea decides on her own whether it's worth reacting to. A turn sent in
    pieces (`early_id`, `follows`) is joined first, as on /discord/audio.
    """
    # the registry is keyed by name, and each name has its own interface:
    # what this one perceives is not what the others do
    voice: Any = brain.skill_registry.get("voice:discord") if brain.skill_registry else None
    pieces = getattr(voice, "pieces", None) if (early_id or follows) else None
    piece = early_id or f"{follows}+rest"
    if pieces is not None:
        pieces.begin(piece, follows)
    transcript = ""
    try:
        try:
            with _saved(file, "temp_discord") as path:
                if brain.stt:
                    # off the loop: a transcription here froze every other channel too
                    transcript = await (
                        pieces.transcribe(piece, brain.stt.transcribe, str(path))
                        if pieces is not None else
                        asyncio.to_thread(brain.stt.transcribe, str(path)))
                    logger.info(f"Overheard: [{username}] '{transcript}'")
        finally:
            if pieces is not None:
                pieces.heard(piece, transcript)

        if pieces is not None:
            whole = await pieces.finish(piece, wait=bool(early_id))
            if whole is None:
                return {"status": "pending", "transcript": transcript}
            transcript = whole

        if transcript and transcript.strip() and transcript != "[Unintelligible]":
            if voice is not None and hasattr(voice, "perceive"):
                voice.perceive(transcript, username, user_id=user_id,
                               whitelisted=whitelisted, listeners=listeners)

        return {"status": "perceived", "transcript": transcript}
    except Exception as e:
        logger.error(f"Overheard transcript error: {e}")
        return {"status": "error", "transcript": "",
                "error": "Could not transcribe that. Check the engine log."}
    finally:
        # after the perception is on the bus: the mind may be waiting for it
        voice_surface: Any = brain.skill_registry.get("voice:discord") if brain.skill_registry else None
        if voice_surface is not None and hasattr(voice_surface, "transcribed"):
            voice_surface.transcribed(user_id)
