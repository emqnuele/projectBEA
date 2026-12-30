"""The one sliding context window.

One mind, one log: every turn appends here instead of scattering across a
live rolling list and per-channel SQLite histories as two sources of truth
that never read each other. The window breathes — it fills up to the
trigger, and a handoff brings it back down to a recap plus the hot present —
because the cold past is compressed while the ongoing stays verbatim, rather
than sitting pinned at the ceiling.

Every entry is tagged with the conversation `key` it belongs to ("stage" for
the live room). The follow-up gate and the cooldowns read these tags — never
the message stream — so "are they answering me" costs no query.

The window lives in RAM while she talks and reaches disk in the background:
appends only mark it dirty, a flush after each turn writes it in one
transaction, and stopping the mind flushes it synchronously. A window built
without a store behaves the same and simply forgets on exit.
"""

import json
import time
from typing import Any, Collection, Dict, List, Optional, Set, Tuple

from src.core.agent.messages import assistant_to_message, tool_result_message
from src.core.agent.types import AssistantMessage, ToolCall
from src.core.expression import tags
from src.core.mind.moods import DEFAULT_MOOD
from src.core.mind.routing import STAGE, channel_of, platform_of
from src.core.mind.token_budget import (
    MESSAGE_OVERHEAD_TOKENS,
    BudgetEntry,
    TokenBudget,
    estimate_tokens,
    split_hot_cold,
    truncate_to_budget,
)
from src.utils.logger import get_logger

logger = get_logger("bea.mind.window")

# verbatim overlap carried across a swap so a sentence or decision is never
# cut in half at the boundary
SWAP_OVERLAP_TOKENS = 5_000

# measured on deepseek-v4-flash: a line replayed as a call bills 68-71 more tokens
REPLAYED_CALL_TOKENS = 70

# a pause shorter than this is still the same conversation
GAP_S = 20 * 60.0

# what a replayed call answers: the line was spoken, or it was sent
SPOKEN = "Spoken."
SENT = "Sent."


# how a line she said with a tool she no longer has is told back to her: replayed
# as a call, it would teach her to reach for something that is not there
_PAST = {
    "speak": "you said this out loud, when you had a voice",
    "dashboard_reply": "you wrote this on the dashboard",
    "mc_chat": "you typed this in the game chat",
}


# an entry that is a tool she used: its call and what came back, as one json
# object, so a trim or a handoff can never keep one half of the pair
ACTION = "action"

# the most one tool's result, and one call's arguments, carry into the window:
# a page she read or a house she drew would otherwise be paid for on every turn
RESULT_LIMIT = 1_200
ARGUMENTS_LIMIT = 1_500


def action_content(tool: str, arguments: Dict[str, Any], result: str) -> str:
    """One thing she did, as the entry keeps it."""
    written = json.dumps(arguments or {}, ensure_ascii=False, default=str)
    kept: Dict[str, Any] = {"tool": tool, "result": _short(str(result), RESULT_LIMIT)}
    if len(written) <= ARGUMENTS_LIMIT:
        kept["arguments"] = json.loads(written)
    else:
        # never replayed as a call: cut arguments would teach her to write cut ones
        kept["gist"] = _short(written, ARGUMENTS_LIMIT // 4)
    return json.dumps(kept, ensure_ascii=False)


def read_action(content: str) -> Optional[Dict[str, Any]]:
    """The thing she did behind an entry, or None for an entry that was cut."""
    try:
        done = json.loads(content)
    except (TypeError, ValueError):
        return None
    return done if isinstance(done, dict) and done.get("tool") else None


def action_line(content: str) -> str:
    """One thing she did, in words: for the recap, and for a tool she no longer has."""
    done = read_action(content)
    if done is None:
        return _short(str(content), RESULT_LIMIT)
    given = done.get("gist") or ", ".join(
        f"{k}={v}" for k, v in (done.get("arguments") or {}).items())
    result = " ".join(str(done.get("result") or "").split())
    return f"{done['tool']}({given})" + (f" -> {result}" if result else "")


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def entry_tokens(role: str, content: str) -> int:
    """What one entry costs in the context, the way `replay` hands it over."""
    tokens = estimate_tokens(content) + MESSAGE_OVERHEAD_TOKENS
    if role in ("assistant", ACTION):
        tokens += REPLAYED_CALL_TOKENS
    return tokens


def said_with(payload: Dict[str, Any]) -> str:
    """The tool one of her lines went out through."""
    if payload.get("tool"):
        return str(payload["tool"])
    return "speak" if payload.get("key", STAGE) == STAGE else "send_message"


def gap_note(before: Optional[float], after: Optional[float]) -> str:
    """The time that went by between two entries, when it is enough to matter.

    Read back with nothing between them, yesterday's goodnight and today's
    hello are one conversation. Counted between the two entries and never from
    now: a note that changed every turn would cost the prefix cache.
    """
    if not before or not after or after - before < GAP_S:
        return ""
    minutes = int((after - before) // 60)
    if minutes < 60:
        passed = f"{minutes} minutes"
    elif minutes < 36 * 60:
        hours = round(minutes / 60)
        passed = "an hour" if hours == 1 else f"{hours} hours"
    else:
        passed = f"{round(minutes / 1440)} days"
    return f"[{passed} go by]"


def replayed(entry: BudgetEntry,
             armed: Optional[Collection[str]] = None) -> List[Dict[str, Any]]:
    """One entry as the model reads it back.

    Her lines were never plain text: she said them through `speak` and wrote
    them through `send_message`, and plain text is thinking nobody hears.
    Replayed as plain assistant text, every one of them taught the opposite,
    and the history outweighed the manual. `armed` is what she can call now;
    None takes every tool to be there.
    """
    payload = entry.payload if isinstance(entry.payload, dict) else {}
    role = payload.get("role", "user")
    content = payload.get("content", "")
    if role == ACTION:
        return _replayed_action(entry.seq, content, armed)
    if role != "assistant":
        return [{"role": role, "content": content}]

    key = payload.get("key", STAGE)
    tool = said_with(payload)
    if armed is not None and tool in _PAST and tool not in armed:
        return [{"role": "user", "content": f"[{_PAST[tool]}: {tags.strip(content)}]"}]
    if tool in ("dashboard_reply", "mc_chat"):
        call = ToolCall(id=f"said_{entry.seq}", name=tool, arguments={"message": content})
        result = SENT
    elif tool == "speak":
        call = ToolCall(id=f"said_{entry.seq}", name="speak", arguments={
            "mood": payload.get("mood") or DEFAULT_MOOD, "message": content})
        result = SPOKEN
    else:
        arguments = {"platform": platform_of(key), "channel": channel_of(key) or "",
                     "text": content}
        # only where it was read out loud, and there the schema asks for one
        if payload.get("mood"):
            arguments["mood"] = payload["mood"]
        # a history of answers that quote nobody teaches her never to quote
        if payload.get("reply_to"):
            arguments["reply_to"] = payload["reply_to"]
        call = ToolCall(id=f"said_{entry.seq}", name="send_message", arguments=arguments)
        result = SENT
    return [assistant_to_message(AssistantMessage(content="", tool_calls=[call])),
            tool_result_message(call, result)]


def _replayed_action(seq: int, content: str,
                     armed: Optional[Collection[str]]) -> List[Dict[str, Any]]:
    """A tool she used, as the call it was and what it answered."""
    done = read_action(content)
    if (done is None or "arguments" not in done
            or (armed is not None and done["tool"] not in armed)):
        return [{"role": "user", "content": f"[what you did: {action_line(content)}]"}]
    call = ToolCall(id=f"did_{seq}", name=done["tool"], arguments=done["arguments"])
    return [assistant_to_message(AssistantMessage(content="", tool_calls=[call])),
            tool_result_message(call, str(done.get("result") or ""))]


class SingleContext:
    """Versioned, token-budgeted, append-only context log.

    Single-threaded by contract: every `append` and every swap runs on the
    event loop thread, so the synchronous swap is atomic and no lock is
    needed. Never append from a surface callback or worker thread — a
    threaded write racing a swap would be silently lost.
    """

    def __init__(self, budget: Optional[TokenBudget] = None, *, hot_tokens: int = 30_000,
                 store: Optional[Any] = None):
        self.budget = budget or TokenBudget()
        # duck-typed on purpose: the window knows nothing about SQLite, only
        # that something may want add/drop/replace/load/version
        self.store = store
        # the hot present can never exceed the ceiling: promising more verbatim
        # than fits forces the swap to silently drop the present it just kept
        self.hot_tokens = self._clamp_hot(hot_tokens)
        self.version = 0
        self._entries: List[BudgetEntry] = []
        # ram first: appends never touch the disk, they only say it is stale.
        # the flush after each turn (and the synchronous one at shutdown) is
        # what carries the window over, in a single transaction
        self._dirty = False
        # what orders two writes to the store. `version` cannot: it only moves
        # on a swap or a clear, so two flushes of the same window share it and
        # a stale one would be indistinguishable from a fresh one
        self._write_seq = 0
        # running total: total_tokens is o(1), never a scan per append
        self._total = 0
        self._next_seq = 1
        # which of her ways of talking the rendered entries were rendered for
        self._wired_for: Optional[frozenset] = None
        # tokens dropped by the emergency valve without ever being summarized:
        # cumulative, so unsummarized amnesia stays auditable from status()
        self.evicted_tokens = 0

    def _clamp_hot(self, hot_tokens: Any) -> int:
        return min(max(1_000, int(hot_tokens)), max(1_000, self.budget.max_tokens))

    def retarget(self, budget: TokenBudget, hot_tokens: int) -> bool:
        """Resizes the live window in place. Returns whether anything changed.

        Loop thread only, like every other write: it may evict, and an eviction
        racing an append would lose the running total. The valve runs here and
        not at the next append so that a ceiling lowered from the dashboard is
        honoured while she is idle too — otherwise the window would sit over
        its own ceiling, and say so, until somebody happened to speak.

        Nothing is re-estimated: entries keep the token counts they were
        measured with, so resizing costs one pass over what no longer fits and
        nothing at all when the window is already smaller than the new ceiling.
        """
        same = (budget.max_tokens == self.budget.max_tokens
                and budget.trigger_tokens == self.budget.trigger_tokens
                and self._clamp_hot(hot_tokens) == self.hot_tokens)
        if same:
            return False
        self.budget = budget
        self.hot_tokens = self._clamp_hot(hot_tokens)
        # a lowered ceiling trims the same way an append over it would: oldest
        # first, the continuity bridge pinned, and every dropped token counted
        # as unsummarized amnesia rather than quietly vanishing
        while self._total > self.budget.max_tokens and len(self._entries) > 1:
            self._evict_oldest()
        self._shrink_lone_entry()
        return True

    def __len__(self) -> int:
        return len(self._entries)

    def entry_count(self) -> int:
        """number of entries without building the message list."""
        return len(self._entries)

    # --- writing ----------------------------------------------------------

    def append(self, role: str, content: str, ts: Optional[float] = None, key: str = "stage",
               author: str = "", addressee: str = "", mood: str = "",
               reply_to: str = "", tool: str = "") -> BudgetEntry:
        """Appends one message. Entries are atomic: never split by the trim.

        `mood` is the face one of her spoken lines was said with, so the line
        comes back as the `speak` call it was; `reply_to` is the message a
        written one quoted; `tool` is what it went out through, when that is
        neither of the two.
        """
        content = truncate_to_budget(content, self.budget.max_tokens)
        entry = BudgetEntry(tokens=entry_tokens(role, content),
                            ts=ts or time.time(),
                            payload={"role": role, "content": content, "key": key,
                                     "author": author, "addressee": addressee,
                                     "mood": mood, "reply_to": reply_to,
                                     "tool": tool},
                            seq=self._next_seq)
        self._next_seq += 1
        self._entries.append(entry)
        self._total += entry.tokens

        # emergency valve: if handoff is broken, don't brick the context.
        # system entries (the [earlier] bridge) are pinned: trimming the one
        # thing that reconstructs the past first defeats the handoff.
        while self._total > self.budget.max_tokens and len(self._entries) > 1:
            self._evict_oldest()
        self._shrink_lone_entry()

        self._dirty = True
        return entry

    def append_action(self, tool: str, arguments: Dict[str, Any], result: str,
                      ts: Optional[float] = None, key: str = STAGE) -> BudgetEntry:
        """Appends one thing she did: the tool, what she gave it, what came back.

        Without these the window held only what she said, and a history of
        nothing but talking is the strongest lesson there is to only talk:
        measured live, 31% of turns acted on a short window and 4% on a long one.
        """
        return self.append(ACTION, action_content(tool, arguments, result),
                           ts=ts, key=key, tool=tool)

    def _shrink_lone_entry(self) -> None:
        """Pathological single entry still over the ceiling (prose reserve,
        estimator skew, a ceiling lowered under it): shrink it in place rather
        than pinning the window at a size it can never come back down from."""
        if self._total <= self.budget.max_tokens or len(self._entries) != 1:
            return
        only = self._entries[0]
        payload = only.payload if isinstance(only.payload, dict) else {}
        shrunk = truncate_to_budget(str(payload.get("content", "")),
                                    self.budget.max_tokens)
        self._total -= only.tokens
        only.tokens = entry_tokens(str(payload.get("role", "user")), shrunk)
        if isinstance(only.payload, dict):
            only.payload["content"] = shrunk
        only.wire = None
        self._total += only.tokens
        self._dirty = True

    def _evict_oldest(self) -> None:
        """drops the oldest evictable entry, sparing the continuity bridge."""
        for i, e in enumerate(self._entries):
            payload = e.payload if isinstance(e.payload, dict) else {}
            if payload.get("role") != "system":
                self._total -= e.tokens
                self.evicted_tokens += e.tokens
                del self._entries[i]
                self._dirty = True
                return
        oldest = self._entries.pop(0)
        self._total -= oldest.tokens
        self.evicted_tokens += oldest.tokens
        self._dirty = True

    def clear(self, bridge: str = "") -> None:
        """Empties the window. The one thing allowed to call this is the
        consolidation: she wakes up with what she dreamt, not with the evening.

        `bridge` is what that consolidation wants to hand the next window —
        the same `[EARLIER]` system entry a handoff produces, pinned against
        the valve rather than trimmed first.
        """
        self._entries = []
        self._total = 0
        if bridge:
            tokens = estimate_tokens(bridge) + MESSAGE_OVERHEAD_TOKENS
            self._entries.append(BudgetEntry(
                tokens=tokens, ts=time.time(),
                payload={"role": "system", "content": bridge, "key": "stage",
                         "author": "", "addressee": ""},
                seq=0))
            self._total = tokens
        self.version += 1
        self._persist()

    # --- persistence --------------------------------------------------------

    @staticmethod
    def _row(entry: BudgetEntry) -> Dict[str, Any]:
        payload = entry.payload if isinstance(entry.payload, dict) else {}
        return {"seq": entry.seq, "ts": entry.ts, "tokens": entry.tokens,
                "role": payload.get("role", "user"),
                "content": payload.get("content", ""),
                "key": payload.get("key", "stage"),
                "author": payload.get("author", ""),
                "addressee": payload.get("addressee", ""),
                "mood": payload.get("mood", ""),
                "reply_to": payload.get("reply_to", ""),
                "tool": payload.get("tool", "")}

    def to_rows(self) -> List[Dict[str, Any]]:
        """The window as plain rows, oldest first."""
        return [self._row(e) for e in self._entries]

    @property
    def needs_flush(self) -> bool:
        """Whether the disk is behind the ram: anything to carry over."""
        return self._dirty and self.store is not None

    def mark_dirty(self) -> None:
        """Says the disk is stale. A background flush that lost its race
        against a swap calls this instead of retrying: the swap persisted a
        newer window itself, and what is still missing flushes next turn."""
        if self.store is not None:
            self._dirty = True

    def _next_write(self) -> int:
        """The seq for the next write. Strictly rising, never reused."""
        self._write_seq += 1
        return self._write_seq

    def flush_snapshot(self) -> Optional[tuple]:
        """The rows, version and write seq, or None when there is nothing to do.

        Built on the loop thread: the snapshot is plain data, so the write
        itself can happen elsewhere while the conversation goes on. The seq is
        taken here, not at the write, so two snapshots land in the order they
        were taken however long their writes take.
        """
        if not self.needs_flush:
            return None
        snapshot = (self.to_rows(), self.version, self._next_write())
        self._dirty = False
        return snapshot

    def flush(self) -> bool:
        """Carries the ram over to the disk, synchronously.

        The shutdown path calls this: stopping is the one moment blocking
        on the disk is correct. Returns whether anything was written.
        """
        snapshot = self.flush_snapshot()
        if snapshot is None:
            return False
        if self.store is None:
            return False
        try:
            rows, version, write_seq = snapshot
            return bool(self.store.replace(rows, version, write_seq=write_seq))
        except Exception as e:  # a window that cannot be saved still works
            logger.warning(f"Could not save the window: {e}")
            self.mark_dirty()
            return False

    def _persist(self) -> None:
        """The whole window at once: what a swap or a clear produces.

        Synchronous on purpose: swaps and clears are rare, and whoever
        emptied or replaced the window needs it durable before going on —
        a flush snapshotted pages ago must never land on top of it.
        """
        if self.store is None:
            return
        try:
            self.store.replace(self.to_rows(), self.version,
                               write_seq=self._next_write())
            self._dirty = False
        except Exception as e:
            logger.warning(f"Could not save the window: {e}")

    def restore(self) -> int:
        """Rebuilds the window from the store. Returns how many entries came back.

        Called once at start-up, before the first turn: the follow-up gate and
        the cooldowns read the window, so without this a restart leaves them
        blind to a conversation that is minutes old.
        """
        if self.store is None:
            return 0
        try:
            rows = self.store.load()
            version = int(self.store.version())
            # picked up where the last run left it: a seq that restarted from
            # zero would be rejected as stale by its own store
            self._write_seq = int(getattr(self.store, "write_seq", lambda: 0)())
        except Exception as e:
            logger.warning(f"Could not restore the window: {e}")
            return 0
        self._entries = [
            BudgetEntry(tokens=int(r["tokens"]), ts=float(r["ts"]),
                        payload={"role": r["role"], "content": r["content"],
                                 "key": r["key"], "author": r["author"],
                                 "addressee": r["addressee"],
                                 "mood": r.get("mood", ""),
                                 "reply_to": r.get("reply_to", ""),
                                 "tool": r.get("tool", "")},
                        seq=int(r["seq"]))
            for r in rows
        ]
        self._total = sum(e.tokens for e in self._entries)
        self._next_seq = max((e.seq for e in self._entries), default=0) + 1
        self.version = version
        self._dirty = False
        return len(self._entries)

    # --- reading ----------------------------------------------------------

    @property
    def total_tokens(self) -> int:
        """Current window size in tokens."""
        return self._total

    def status(self) -> Dict[str, Any]:
        """Budget state for the dashboard and the handoff trigger."""
        total = self.total_tokens
        return {
            "version": self.version,
            "total_tokens": total,
            "max_tokens": self.budget.max_tokens,
            "trigger_tokens": self.budget.trigger_tokens,
            "hot_tokens": self.hot_tokens,
            "needs_handoff": self.budget.needs_handoff(total),
            "over_max": self.budget.over_max(total),
            "valve_evicted_tokens": self.evicted_tokens,
        }

    def messages(self, key: Optional[str] = None) -> List[Dict[str, Any]]:
        """The log as plain message dicts, oldest first, optionally filtered by conversation key."""
        out = []
        for e in self._entries:
            msg = dict(e.payload)
            msg_key = msg.pop("key", "stage")
            # System and handoff messages (role system) belong everywhere.
            if key is None or msg.get("role") == "system" or msg_key == key:
                out.append(msg)
        return out

    def replay(self, armed: Optional[Collection[str]] = None) -> List[Dict[str, Any]]:
        """The window as the model reads it, oldest first: her lines as calls.

        `messages` is the log as it was written down; this is the same log
        on the wire. Ids come from `seq`, so the same window always replays
        the same way and the provider's prefix cache survives the turn. Only a
        tool she has used being armed or disarmed renders it again.
        """
        wired_for = None if armed is None else frozenset(
            t for t in self._tools_used() if t in armed)
        if wired_for != self._wired_for:
            self._wired_for = wired_for
            for e in self._entries:
                e.wire = None
        out: List[Dict[str, Any]] = []
        before: Optional[float] = None
        for e in self._entries:
            gap = gap_note(before, e.ts)
            if gap:
                out.append({"role": "user", "content": gap})
            before = e.ts
            if e.wire is None:
                e.wire = replayed(e, armed)
            out.extend(dict(m) for m in e.wire)
        return out

    def _tools_used(self) -> Set[str]:
        """Every tool the entries would be replayed as a call of."""
        used = set(_PAST)
        for e in self._entries:
            payload = e.payload if isinstance(e.payload, dict) else {}
            if payload.get("role") == ACTION:
                used.add(str(payload.get("tool") or ""))
        return used

    # --- what the follow-up gate reads ------------------------------------

    def turns_for(self, key: str, limit: int = 30) -> List[Dict[str, str]]:
        """Recent turns of one conversation as role/identity/addressee/content.

        The follow-up gate ("are they answering me") reads this, never SQLite:
        the window is the only context, so it is also the only witness.
        """
        out = []
        for e in self._entries:
            payload = e.payload if isinstance(e.payload, dict) else {}
            if payload.get("key", "stage") != key:
                continue
            role = payload.get("role", "user")
            if role == ACTION:
                continue  # something she did is nothing anybody said
            out.append({
                "role": "bea" if role == "assistant" else "user",
                "identity": payload.get("author", ""),
                "addressee": payload.get("addressee", ""),
                "content": payload.get("content", ""),
            })
        return out[-limit:]

    def seconds_since_bea(self, key: str, now: Optional[float] = None) -> Optional[float]:
        """How long ago she last spoke in this conversation, if she ever did."""
        now = time.time() if now is None else now
        for e in reversed(self._entries):
            payload = e.payload if isinstance(e.payload, dict) else {}
            if payload.get("key", "stage") != key:
                continue
            if payload.get("role") == "assistant":
                return now - e.ts
        return None

    def activity_count(self, key: str, window_seconds: float = 120.0,
                       now: Optional[float] = None) -> int:
        """User lines in this conversation inside the recent window."""
        now = time.time() if now is None else now
        count = 0
        for e in self._entries:
            payload = e.payload if isinstance(e.payload, dict) else {}
            if payload.get("key", "stage") != key:
                continue
            if payload.get("role") == "user" and now - e.ts <= window_seconds:
                count += 1
        return count

    def began_at(self) -> Optional[float]:
        """When the oldest thing still in here was said."""
        return next((e.ts for e in self._entries
                     if isinstance(e.payload, dict) and e.payload.get("role") != "system"), None)

    def said_lately(self, role: str, limit: int, key: Optional[str] = None) -> List[str]:
        """The last lines of hers ("assistant") or of everybody else ("user"),
        everywhere or in one conversation."""
        out: List[str] = []
        for e in reversed(self._entries):
            payload = e.payload if isinstance(e.payload, dict) else {}
            if key is not None and payload.get("key", "stage") != key:
                continue
            if payload.get("role") == role and payload.get("content"):
                out.append(str(payload["content"]))
                if len(out) >= limit:
                    break
        return out[::-1]

    def recent_authors(self, key: str, window_seconds: float = 600.0,
                       now: Optional[float] = None) -> Set[str]:
        """Who wrote in this conversation lately: more than one is a crowd."""
        now = time.time() if now is None else now
        people: Set[str] = set()
        for e in self._entries:
            payload = e.payload if isinstance(e.payload, dict) else {}
            if payload.get("key", "stage") != key or payload.get("role") != "user":
                continue
            if payload.get("author") and now - e.ts <= window_seconds:
                people.add(payload["author"])
        return people

    def live_keys(self, window_seconds: float = 6 * 3600.0,
                  now: Optional[float] = None) -> List[str]:
        """Conversation keys with recent traffic, newest first (never "stage")."""
        now = time.time() if now is None else now
        last: Dict[str, float] = {}
        for e in self._entries:
            payload = e.payload if isinstance(e.payload, dict) else {}
            key = payload.get("key", "stage")
            if key == "stage":
                continue
            if now - e.ts <= window_seconds:
                last[key] = e.ts
        return sorted(last, key=lambda k: last[k], reverse=True)

    # --- handoff ----------------------------------------------------------

    def snapshot_for_handoff(self) -> Tuple[List[BudgetEntry], List[BudgetEntry]]:
        """Splits compressible past (cold) from ongoing present (hot)."""
        return split_hot_cold(self._entries, hot_tokens=self.hot_tokens)

    @staticmethod
    def apply_overlap(cold: List[BudgetEntry], hot: List[BudgetEntry],
                      overlap_tokens: int = SWAP_OVERLAP_TOKENS) -> Tuple[List[BudgetEntry], List[BudgetEntry]]:
        """Moves the cold tail into the carried set verbatim.

        Returns (cold_to_summarize, carried): the newest cold entries worth up
        to `overlap_tokens` travel verbatim so a sentence or decision is never
        cut in half at the boundary, and are excluded from the prose summary
        so they are not stored twice.
        """
        overlap: List[BudgetEntry] = []
        total = 0
        while cold and total + cold[-1].tokens <= overlap_tokens:
            entry = cold.pop()
            overlap.append(entry)
            total += entry.tokens
        overlap.reverse()
        return cold, overlap + list(hot)

    def handoff_cut(self) -> Tuple[List[BudgetEntry], int]:
        """What the handoff summarizes, and the seq it summarizes up to.

        Everything after the cut stays verbatim — the hot present, the overlap
        that keeps a sentence whole, and whatever arrives while the worker is
        still writing. The cut is a seq rather than a list of entries so that
        the next window is read off the window as it is at the swap, not as it
        was when the handoff began.
        """
        cold, _ = self.apply_overlap(*self.snapshot_for_handoff())
        return cold, (cold[-1].seq if cold else -1)

    def slide(self, handoff_text: str, cut_seq: int) -> Dict[str, Any]:
        """Opens the next window: the recap, then every line after the cut.

        Nothing after the cut was summarized, so nothing after it is dropped
        to make the window smaller: it only yields to the ceiling, oldest
        first, and what that costs is counted as unsummarized amnesia.
        Synchronous: no await, the loop never yields mid-swap.
        """
        # old bridges never travel verbatim: the new recap already chains them
        carried = [e for e in self._entries if e.seq > cut_seq
                   and not (isinstance(e.payload, dict) and e.payload.get("role") == "system")]
        prose_tokens = estimate_tokens(handoff_text) + MESSAGE_OVERHEAD_TOKENS if handoff_text else 0
        total = sum(e.tokens for e in carried)
        while carried and total + prose_tokens > self.budget.max_tokens:
            dropped = carried.pop(0)
            total -= dropped.tokens
            self.evicted_tokens += dropped.tokens
        new_entries: List[BudgetEntry] = []
        if handoff_text:
            new_entries.append(BudgetEntry(
                tokens=prose_tokens, ts=time.time(),
                payload={"role": "system", "content": handoff_text,
                         "key": "stage", "author": "", "addressee": ""},
                seq=0))
        new_entries.extend(carried)
        self._entries = new_entries
        self._total = prose_tokens + total
        self.version += 1
        self._persist()
        return {**self.status(), "carried": len(carried)}

    def swap(self, handoff_text: str) -> Dict[str, Any]:
        """Cuts and slides in one step, for callers with the recap already written."""
        _, cut = self.handoff_cut()
        return self.slide(handoff_text, cut)
