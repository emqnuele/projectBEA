"""A turn from the call that arrives in pieces, joined once it is over.

The bot sends what was said since the last silence a moment into each one,
while it is still deciding whether the silence is a breath or the end. Each
piece is transcribed as it arrives; the bot then settles it:

- `more`: they went on. The words are kept for the piece that follows.
- `end`: the turn is over on this piece. Its words, and those of every piece
  before it, go to the mind as one line.
- `again`: they went on after a pause too short to cut at. The piece is not one:
  its audio comes again, whole, with the next.
- `drop`: the turn will never be finished (they left, or it went out whole
  after all). Every piece of it is forgotten.

The last piece of a turn may also come with no verdict to wait for: the rest
of what they said, sent once the turn is over, which ends it by arriving.

A verdict and its piece travel separately and may land in either order, so a
verdict for a piece not seen yet is kept for it.
"""

import asyncio
import time
from typing import Callable, Dict, List, Optional, Set, Tuple

from src.utils import aio
from src.utils.logger import get_logger

logger = get_logger("bea.skills.voice.early")

MORE = "more"
END = "end"
AGAIN = "again"
DROP = "drop"
VERDICTS = (MORE, END, AGAIN, DROP)

# how long a piece waits for its verdict, or for the words of the pieces before
# it: the bot settles one within a hangover, and a transcription takes about a
# second, so this only ever runs out on a bot or a transcriber that is gone
PATIENCE_S = 10.0

# how long anything about a turn nobody finished is kept
STALE_S = 60.0

# what a transcriber says when it heard nothing it could write down
UNINTELLIGIBLE = "[Unintelligible]"


class TurnPieces:
    """The pieces of the turns in flight, keyed by the bot's id for each."""

    def __init__(self, patience: float = PATIENCE_S):
        self.patience = patience
        self._words: Dict[str, asyncio.Future] = {}
        self._follows: Dict[str, Optional[str]] = {}
        self._born: Dict[str, float] = {}
        self._waiting: Dict[str, asyncio.Future] = {}
        self._settled: Dict[str, Tuple[str, float]] = {}
        # the pieces of a turn that is over and being joined
        self._closing: Set[str] = set()
        # whether the transcriber takes one clip at a time, asked at each piece
        self.one_at_a_time: Callable[[], bool] = lambda: False
        self._ears = asyncio.Lock()
        # what became of the pieces that had a verdict to wait for
        self.counts = {MORE: 0, END: 0, AGAIN: 0, DROP: 0}

    # --- the bot's side --------------------------------------------------------

    def settle(self, piece_id: str, verdict: str) -> None:
        """The bot's verdict on a piece."""
        if verdict not in VERDICTS:
            raise ValueError(f"not a verdict: {verdict!r}")
        waiting = self._waiting.get(piece_id)
        if waiting is not None and not waiting.done():
            waiting.set_result(verdict)
            return
        if verdict == DROP and piece_id in self._follows:
            # its own route already returned on `more`: nobody is left to forget it
            self._forget(piece_id)
            self.counts[DROP] += 1
            return
        self._settled[piece_id] = (verdict, time.monotonic())

    # --- the route's side ------------------------------------------------------

    def begin(self, piece_id: str, follows: Optional[str]) -> None:
        """A piece arrived and is about to be transcribed."""
        self._purge()
        self._words[piece_id] = asyncio.get_running_loop().create_future()
        self._follows[piece_id] = follows
        self._born[piece_id] = time.monotonic()

    async def transcribe(self, piece_id: str, transcribe: Callable[[str], str],
                         path: str) -> str:
        """The words of one piece, off the loop. Nothing for one taken back meanwhile.

        Most transcribers on this machine are given one clip at a time: by the time
        one gets to a piece they may have gone on, and reading it would only keep
        the next one, which holds the same words and more, waiting.
        """
        if not self.one_at_a_time():
            return await self._read(piece_id, transcribe, path)
        async with self._ears:
            return await self._read(piece_id, transcribe, path)

    async def _read(self, piece_id: str, transcribe: Callable[[str], str], path: str) -> str:
        if self._settled.get(piece_id, ("",))[0] in (AGAIN, DROP):
            return ""
        return await asyncio.to_thread(transcribe, path)

    def heard(self, piece_id: str, text: str) -> None:
        """Its words, as soon as they exist, for any piece that follows it."""
        words = self._words.get(piece_id)
        if words is not None and not words.done():
            words.set_result(text or "")

    async def finish(self, piece_id: str, wait: bool) -> Optional[str]:
        """The whole line once the turn ends on this piece, else None.

        `wait` is whether the piece has a verdict coming; the rest of a turn,
        sent once it was over, does not.
        """
        verdict = await self._verdict(piece_id) if wait else END
        if wait:
            self.counts[verdict] += 1
        if verdict == MORE:
            return None
        if verdict == AGAIN:
            self._forget_one(piece_id)
            return None
        chain = self._chain(piece_id)
        self._closing.update(chain)
        try:
            if verdict == DROP:
                return None
            return await self._join(chain)
        finally:
            for pid in chain:
                self._forget_one(pid)

    def going_on(self, piece_id: str) -> bool:
        """Whether this piece belongs to a turn that is not over."""
        return piece_id in self._words and piece_id not in self._closing

    async def if_it_ends_here(self, piece_id: str) -> str:
        """The whole line, should the turn turn out to be over on this piece.

        Read without taking it. Empty once the bot has said what the piece is:
        there is nothing left to guess.
        """
        text = await self._join(self._chain(piece_id))
        return "" if piece_id in self._settled else text

    async def so_far(self, piece_id: str) -> str:
        """What a turn still going on has said that nobody was told, taken once.

        The words handed over here are blanked in the chain, so the line that
        closes the turn carries only what came after them.
        """
        chain = self._chain(piece_id)
        text = await self._join(chain)
        # it ended while the words were being gathered: they went out whole
        if piece_id not in self._words or piece_id in self._closing:
            return ""
        for pid in chain:
            told: asyncio.Future = asyncio.get_running_loop().create_future()
            told.set_result("")
            self._words[pid] = told
        return text

    def pending(self) -> int:
        return len(self._words)

    # --- inside ----------------------------------------------------------------

    async def _verdict(self, piece_id: str) -> str:
        early = self._settled.pop(piece_id, None)
        if early is not None:
            return early[0]
        waiting: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[piece_id] = waiting
        try:
            return await aio.wait_for(waiting, self.patience)
        except TimeoutError:
            logger.warning(f"Piece {piece_id} of a turn was never settled; dropping the turn")
            return DROP
        finally:
            self._waiting.pop(piece_id, None)

    def _chain(self, piece_id: str) -> List[str]:
        """This piece and every one before it, oldest first."""
        chain: List[str] = []
        pid: Optional[str] = piece_id
        while pid is not None and pid not in chain:
            chain.append(pid)
            pid = self._follows.get(pid)
        return list(reversed(chain))

    async def _join(self, chain: List[str]) -> str:
        texts = []
        for pid in chain:
            words = self._words.get(pid)
            if words is None:
                continue
            try:
                text = await aio.wait_for(asyncio.shield(words), self.patience)
            except TimeoutError:
                logger.warning(f"Piece {pid} of a turn was never transcribed; joining without it")
                continue
            text = (text or "").strip()
            if text and text != UNINTELLIGIBLE:
                texts.append(text)
        return " ".join(texts)

    def _forget(self, piece_id: str) -> None:
        for pid in self._chain(piece_id):
            self._forget_one(pid)

    def _forget_one(self, pid: str) -> None:
        self._words.pop(pid, None)
        self._follows.pop(pid, None)
        self._born.pop(pid, None)
        self._closing.discard(pid)

    def _purge(self) -> None:
        now = time.monotonic()
        for pid, born in list(self._born.items()):
            if now - born > STALE_S:
                self._forget_one(pid)
        self._settled = {k: v for k, v in self._settled.items() if now - v[1] <= STALE_S}
