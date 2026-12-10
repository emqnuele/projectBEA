"""Her voice, as something that can be switched off.

Not everybody who runs her wants to hear her: she may only write on Discord, or
only play. The tool and the sound are gated elsewhere (`MindTools` and
`Expression`, both reading `src/core/expression/outlets.py`); this skill is the
switch itself and the prompt that only makes sense while she has a voice.
"""

from typing import Optional

from src.core.expression import outlets
from src.core.mind.operating import BUILTIN_SPEAKING
from src.core.persona import persona_of
from src.core.skills.base import Skill
from src.utils.prompts import prompt_for

PROMPT_PATH = "data/prompts/speak.md"


def speaking_rules(config) -> str:
    """How to use her voice: the file, or the built-in copy when it is gone."""
    return prompt_for(outlets.block(config), "prompt", PROMPT_PATH) or BUILTIN_SPEAKING


class SpeakSkill(Skill):
    """Whether she has a voice at all, and where it may be heard."""

    name = "speak"
    skill_name = outlets.KEY

    @property
    def enabled(self) -> bool:
        # on unless somebody said otherwise: a config from before the switch had a voice
        return outlets.enabled(self.config)

    @property
    def context_section(self) -> Optional[str]:
        # with nowhere to be heard the tool is not there either
        if not self.active or getattr(self.expression, "voice_route", None) is None:
            return None
        return persona_of(self.config).fill(speaking_rules(self.config))
