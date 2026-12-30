"""Typing in the game chat the way she writes on telegram.

`mc_chat` used to hand the whole answer to the mod in one go: three lines came
out as one wall, a line over 256 characters is more than the chat packet takes,
and a newline is an illegal character the server kicks for. Telegram does the
opposite and reads like a person: one line, one message, a pause in front of
each as long as it takes to type it, and somebody writing to her meanwhile makes
her stop. This is that, for a game.

The first line goes out at once and its answer is waited on: the chat has no
"is typing", so a pause in front of it is only her standing there in silence,
and a line the client refuses (a Baritone prefix) has to come back to her as a
failure. The rest are typed out beside her, off the mind's clock.
"""

import asyncio
import re
from typing import Awaitable, Callable, List, Optional, Set

from src.core.expression.humanizer import TextHumanizer
from src.utils.logger import get_logger

logger = get_logger("bea.skills.minecraft.chat")

# what one chat packet carries: a longer line is refused before it leaves
CHAT_LIMIT = 256

# a minecraft account name: what `/msg` can be pointed at
_PLAYER_NAME = re.compile(r"^[A-Za-z0-9_]{1,16}$")

# below a space, DEL, and the formatting sign: the server kicks for any of them
_ILLEGAL = re.compile(r"[\x00-\x1f\x7f§]")

# how a game answer says it did not land
_WENT_WRONG = ("FAILURE", "FAILED", "ERROR", "TIMEOUT", "INTERRUPTED")


def went_wrong(answer: str) -> bool:
    return str(answer).lstrip().upper().startswith(_WENT_WRONG)


def clean_line(text: str) -> str:
    """One line the server will take: no characters it kicks for, one space at most."""
    return " ".join(_ILLEGAL.sub(" ", text or "").split())


def player_name(name: str) -> str:
    """The account name `/msg` needs, or "" when this cannot be one."""
    name = (name or "").strip().lstrip("@")
    return name if _PLAYER_NAME.match(name) else ""


class _Job:
    """One answer on its way into the chat, line by line."""

    __slots__ = ("lines", "done", "stopped", "immediate", "first")

    def __init__(self, lines: List[str], immediate: bool,
                 first: "Optional[asyncio.Future]") -> None:
        self.lines = lines
        self.done = 0
        self.stopped = False
        # the first line goes out without a pause, and its answer is waited on
        self.immediate = immediate
        self.first = first

    @property
    def left(self) -> List[str]:
        return [] if self.stopped else self.lines[self.done:]

    def answer_first(self, answer: str) -> None:
        if self.first is not None and not self.first.done():
            self.first.set_result(answer)


class GameChat:
    """Her hands on the keyboard in the game: one lane, line by line, stoppable."""

    def __init__(self, send: Callable[[str], Awaitable[str]], *,
                 on_lost: Optional[Callable[[List[str], str], None]] = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 chars_per_second: float = 18.0, max_typing_delay: float = 4.0) -> None:
        self._send = send
        # told the lines that never got there, and why, once `say` has answered
        self._on_lost = on_lost
        self._sleep = sleep
        self._timing = TextHumanizer(chars_per_second=chars_per_second,
                                     max_typing_delay=max_typing_delay, sleep=sleep,
                                     hard_limit=CHAT_LIMIT)
        # one answer at a time: two typed at once arrive shuffled together
        self._lane = asyncio.Lock()
        self._typing: List[_Job] = []
        self._tasks: Set[asyncio.Task] = set()

    # --- what an answer becomes -------------------------------------------------

    def split(self, text: str, prefix: str = "") -> List[str]:
        """The chat lines an answer becomes, each one the server will take."""
        limit = max(16, CHAT_LIMIT - len(prefix))
        humanizer = TextHumanizer(sleep=self._sleep, hard_limit=limit)
        lines = (clean_line(c.value) for c in humanizer.split(text))
        return [prefix + line for line in lines if line]

    def backlog(self) -> int:
        """Lines of hers handed over and not yet in the chat."""
        return sum(len(job.left) for job in self._typing)

    def stop(self) -> List[str]:
        """Drops whatever is still waiting to be typed. Returns those lines.

        A line already handed to the mod is on its way and counts as said;
        everything after it is dropped, answers waiting behind it included.
        """
        unsent: List[str] = []
        for job in self._typing:
            unsent.extend(job.left)
            job.stopped = True
            if job.done == 0:
                job.answer_first("INTERRUPTED: somebody wrote to you before you typed it; "
                                 "nothing went out.")
        if unsent:
            logger.info(f"Somebody wrote to her in game while she was typing: "
                        f"{len(unsent)} line(s) of hers dropped.")
        return unsent

    def close(self) -> None:
        """She left the game: nothing more of hers goes out."""
        self.stop()
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()

    # --- typing -----------------------------------------------------------------

    async def say(self, text: str, to: str = "") -> str:
        """Types an answer into the chat, or whispers it to one player.

        Returns what to tell her: the mod's answer to the first line when it went
        out at once, or how many of her lines are still ahead of this one.
        """
        prefix = ""
        if to:
            who = player_name(to)
            if not who:
                return f"ERROR: '{to}' is not a player name you can whisper to."
            prefix = f"/msg {who} "
        lines = self.split(text, prefix)
        if not lines:
            return "ERROR: there was nothing to say."

        ahead = self.backlog()
        immediate = not ahead and not self._lane.locked()
        first = asyncio.get_running_loop().create_future() if immediate else None
        job = _Job(lines, immediate, first)
        self._typing.append(job)
        task = asyncio.create_task(self._type(job))
        # a task nobody holds can be collected before it runs
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

        more = len(lines) - 1
        if first is None:
            # she writes in seconds what takes half a minute to type: without
            # this she adds "still there?" to lines they have not read yet
            return (f"SUCCESS: typing {len(lines)} line(s), behind {ahead} line(s) of yours "
                    "still being typed in the game chat: they have not read those yet.")
        answer = await first
        if went_wrong(answer) or not more:
            return answer
        return f"{answer} ({more} more line(s) on their way, typed out one at a time.)"

    async def _type(self, job: _Job) -> None:
        try:
            async with self._lane:
                for index, line in enumerate(job.lines):
                    if job.stopped:
                        break
                    if not (index == 0 and job.immediate):
                        await self._sleep(self._timing.delay_for(line))
                        if job.stopped:
                            break
                    # counted before the await: once handed over it is on its way,
                    # and stopping now can no longer take it back
                    job.done += 1
                    try:
                        answer = str(await self._send(line))
                    except Exception as e:
                        answer = f"FAILED: {e}"
                    if index == 0:
                        job.answer_first(answer)
                    if went_wrong(answer):
                        job.done -= 1
                        # stopped meanwhile, the lines after it were already accounted for
                        lost = job.left or [line]
                        job.stopped = True
                        if index or not job.immediate:
                            logger.warning(f"A line of hers did not reach the game chat: {answer}")
                            if self._on_lost is not None:
                                self._on_lost(lost, answer)
                        break
        except asyncio.CancelledError:
            job.answer_first("INTERRUPTED: you left the game before it was typed.")
            raise
        finally:
            job.answer_first("INTERRUPTED: nothing went out.")
            if job in self._typing:
                self._typing.remove(job)
