"""The diary pass: one finished sitting into one page she keeps.

It runs on the background model, after she has already answered, and what it
writes is injected back into her context by retrieval for as long as it stays
relevant. That is why it is told which language to write in: a pass that always
wrote English quietly pulled an Italian conversation back towards English every
turn, and the drift looked like it was coming out of the model.
"""

import time
from typing import Dict, Optional

from src.core.agent.llm_client import LLMClient
from src.core.language import write_in
from src.core.persona import Persona
from src.core.timeline import day_name
from src.core.usage import spending_on
from src.utils.logger import get_logger
from src.utils.prompts import load_text

logger = get_logger("bea.skills.memory.generator")

DEFAULT_PROMPT_PATH = "data/prompts/diary.md"

FALLBACK = ("You are a diary writer. Summarize the following conversation in JSON, "
            "with `diary_content` and `tags`.")


# said next to the lists and not only in the prompt file, which the owner may have rewritten
KNOWN = """WHAT YOU ALREADY KNEW
Your own memory from before this day, to get the page right. It is not what happened today:
do not retell it. When a line below is vague and this says what it is about, write the real
thing, as certain as it is here. Where the two disagree, the day below is newer and wins."""


class DiaryGenerator:
    def __init__(self, llm: LLMClient, *, persona: Optional[Persona] = None,
                 language: str = "", timezone: str = "",
                 prompt_path: str = DEFAULT_PROMPT_PATH):
        self.llm = llm
        self.persona = persona or Persona()
        self.language = language
        self.timezone = timezone or ""
        self.prompt_path = prompt_path or DEFAULT_PROMPT_PATH

    @property
    def prompt_template(self) -> str:
        """Read per pass, not cached: it is an editable file like every other."""
        return self.persona.fill(load_text(self.prompt_path, fallback=FALLBACK))

    async def generate_diary(self, transcript: str, *, day: str = "",
                             known: str = "") -> Optional[Dict]:
        """One sitting, already rendered, into one page she keeps.

        The caller hands over the whole stream of that sitting — every surface
        and both sides of every conversation — grouped into blocks. Formatting
        it here from a list of her own replies is what made the pages read
        like a monologue about nobody.

        `day` is the day it is about, which is not the one it is written on, and
        `known` what she had to go on before it: without that a plan made last
        week is a "maybe" to whoever reads only tonight.
        """
        logger.info("DiaryGenerator: Generating diary with active LLM...")

        conversation_text = (transcript or "").strip()
        if not conversation_text:
            return None

        system_prompt = (self.prompt_template
                         .replace("{date}", day or day_name(time.time(), self.timezone))
                         .replace("{language}", write_in(self.language)))
        before = f"{KNOWN}\n\n{known.strip()}\n\n" if known.strip() else ""
        user_prompt = f"{before}CONVERSATION HISTORY:\n{conversation_text}\n\nExisting Tags: []"

        try:
            with spending_on("dream"):
                res = await self.llm.complete_json(user_prompt, system_prompt)
            return res if isinstance(res, dict) else None
        except Exception as e:
            logger.error(f"DiaryGenerator: Generation failed: {e}")
            return None
