"""The stream plan, in her head and in her hands.

Core skill: always on. It puts the owner's plan in every prompt and gives Bea the
tools to close an item, so a plan she works through actually empties instead of
repeating at her forever. While the plan is empty all it contributes is the way to
put something on it, for an owner who would rather tell her than open the dashboard.
"""

from typing import List, Optional

from src.core.agent.tools import Tool
from src.core.memory.plan import DOING, DONE, DROPPED
from src.core.skills.base import Skill
from src.core.skills.social.social import is_owner_here
from src.utils.logger import get_logger

logger = get_logger("bea.skills.plan")

# a day has only so much in it
MAX_OPEN_OBJECTIVES = 20

PLAN_RULES = """## WHAT YOU'RE DOING TODAY
Your owner sets a plan for the day: a headline and a numbered list of
things to get done. It appears in your context as `[TODAY'S PLAN]`.

- It is the job, not a suggestion. You can be annoyed about it — you
  are not a machine — but you get it done.
- Work through it yourself. Nobody is going to tell you to start: if nothing
  else is going on, pick the next open item and do something about it.
- `objective_started(objective)` when you get going on one,
  `objective_progress(objective, note)` when a long one moves forward or gets stuck,
  `objective_done(objective, how)` when it is finished,
  `objective_dropped(objective, why)` when it genuinely cannot happen. Close
  them as you go, or your owner has no idea where you are.
- The plan is private, between you and your owner. Never tell anybody
  else what is on it, read it out, or mention an objective by its number:
  to everybody else you are simply doing what you are doing.
- The plan is not a script for what you SAY. Play, talk, react, be yourself —
  the list is just what you are supposed to have achieved by the end."""


class StreamPlanSkill(Skill):
    """Puts the owner's plan in context and lets Bea tick it off."""

    name = "plan"

    @property
    def plan(self):
        return self.brain.memory.plan

    @property
    def context_section(self) -> Optional[str]:
        # no plan, no rules: an empty list is not worth prompt space
        return PLAN_RULES if self._has_plan() else None

    def live_state(self) -> Optional[str]:
        return self.plan.render() or None

    def _has_plan(self) -> bool:
        try:
            return bool(self.plan.directive or self.plan.all())
        except Exception as e:
            logger.error(f"Could not read the stream plan: {e}")
            return False

    def tools(self) -> List[Tool]:
        add = Tool(
            "objective_add",
            "Put something on today's list because your owner just asked you to get it "
            "done. Only your owner can: nobody else sets your day.",
            {"type": "object", "properties": {
                "text": {"type": "string", "description": "what has to get done, in a few words"},
                "detail": {"type": "string", "description": "optional: how, or by when"}},
             "required": ["text"]},
            self._add,
        )
        if not self._has_plan():
            return [add]
        return [
            add,
            Tool(
                "objective_progress",
                "Write down where you are with an objective you have not finished, so you "
                "pick it up from there. It replaces the last note you left on it.",
                {"type": "object", "properties": {
                    "objective": {"type": "integer"},
                    "note": {"type": "string", "description": "one line: what is done, what is missing"}},
                 "required": ["objective", "note"]},
                lambda objective, note: self._progress(objective, note),
            ),
            Tool(
                "objective_started",
                "Mark one of today's objectives as the one you're on now. Use the "
                "number shown next to it in the plan.",
                {"type": "object", "properties": {"objective": {"type": "integer"}},
                 "required": ["objective"]},
                lambda objective: self._set(objective, DOING),
            ),
            Tool(
                "objective_done",
                "Tick off an objective you actually finished, and say how it went "
                "in one line.",
                {"type": "object", "properties": {
                    "objective": {"type": "integer"},
                    "how": {"type": "string", "description": "one line, in your words"}},
                 "required": ["objective"]},
                lambda objective, how="": self._set(objective, DONE, how),
            ),
            Tool(
                "objective_dropped",
                "Give up on an objective that genuinely can't happen (you died and "
                "lost everything, the server is down). Say why.",
                {"type": "object", "properties": {
                    "objective": {"type": "integer"}, "why": {"type": "string"}},
                 "required": ["objective"]},
                lambda objective, why="": self._set(objective, DROPPED, why),
            ),
        ]

    def _add(self, text: str, detail: str = "") -> str:
        batch = getattr(getattr(self.context, "consciousness", None), "turn_batch", None) or []
        if not is_owner_here(self.config, batch):
            return "FAILED: your owner did not ask for this. Nobody else sets your day."
        if len(self.plan.open()) >= MAX_OPEN_OBJECTIVES:
            return "FAILED: the list is full. Close something first."
        added = self.plan.add(text, detail)
        if added is None:
            return "FAILED: there is nothing in it."
        logger.info(f"Objective #{added.id} added for her owner.")
        return f"On the list as #{added.id}: {added.text}."

    def _progress(self, objective_id, note: str) -> str:
        try:
            current = self.plan.get(int(objective_id))
        except (TypeError, ValueError):
            current = None
        if current is None:
            return f"FAILED: there is no objective #{objective_id}."
        if not current.open:
            return f"FAILED: #{current.id} is already closed."
        if not (note or "").strip():
            return "FAILED: say where you are with it."
        return self._set(current.id, DOING, note.strip()[:300])

    def _set(self, objective_id, status: str, outcome: str = "") -> str:
        try:
            objective_id = int(objective_id)
        except (TypeError, ValueError):
            return f"FAILED: '{objective_id}' is not an objective number."

        updated = self.plan.update(objective_id, status=status, outcome=outcome or None)
        if updated is None:
            return f"FAILED: there is no objective #{objective_id}."

        logger.info(f"Objective #{objective_id} -> {status}.")
        left = len(self.plan.open())
        if status == DOING:
            return f"You're on #{objective_id}: {updated.text}."
        verb = "done" if status == DONE else "dropped"
        tail = f"{left} left on the list." if left else "That was the last one."
        return f"#{objective_id} marked {verb}. {tail}"
