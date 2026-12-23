"""The Piper voices on offer, and under what terms.

They are the community's, each from its own recordings and under its own
licence. This lists only the ones whose licence says plainly that they may be
used, commercially too.
"""

from dataclasses import dataclass
from typing import Dict, Tuple

from src.modules.tts.onnx_model import MODELS_DIR, ModelFiles
from src.utils.logger import get_logger

logger = get_logger("bea.tts.piper")

REPO = "rhasspy/piper-voices"
REVISION = "97f2183611472245675bc257b5849a85ad0e853e"


@dataclass(frozen=True)
class PiperVoice:
    """One voice of the catalogue: where its files are, and under what terms."""

    id: str        # `it_IT-paola-medium`, the name its files carry
    label: str
    licence: str
    megabytes: int = 63

    @property
    def language(self) -> str:
        return self.id.split("_", 1)[0]

    @property
    def files(self) -> ModelFiles:
        locale, name, quality = self.id.split("-")
        base = f"{self.language}/{locale}/{name}/{quality}/{self.id}.onnx"
        return ModelFiles(repo=REPO, revision=REVISION, files=(f"{base}.json", base),
                          folder=f"{MODELS_DIR}/piper", megabytes=self.megabytes)


# The first of each language is the default. Taken from each voice's own model
# card; the ones left out are there under non-commercial terms, or say nothing.
VOICES: Tuple[PiperVoice, ...] = (
    PiperVoice("en_US-ljspeech-medium", "LJ (US)", "public domain"),
    PiperVoice("en_US-kristin-medium", "Kristin (US)", "public domain"),
    PiperVoice("en_US-kathleen-medium", "Kathleen (US)", "CC0"),
    PiperVoice("en_US-john-medium", "John (US)", "public domain"),
    PiperVoice("en_US-bryce-medium", "Bryce (US)", "public domain"),
    PiperVoice("en_US-norman-medium", "Norman (US)", "public domain"),
    PiperVoice("en_US-joe-medium", "Joe (US)", "CC0"),
    PiperVoice("en_US-mike-medium", "Mike (US)", "CC0"),
    PiperVoice("en_US-sam-medium", "Sam (US)", "Apache-2.0"),
    PiperVoice("en_US-ljspeech-high", "LJ (US, slower, cleaner)", "public domain", 114),
    PiperVoice("en_GB-cori-medium", "Cori (UK)", "public domain"),
    PiperVoice("en_GB-alba-medium", "Alba (Scottish)", "CC-BY-4.0"),
    PiperVoice("it_IT-paola-medium", "Paola", "CC0"),
    PiperVoice("it_IT-serena-medium", "Serena", "CC-BY-4.0"),
    PiperVoice("it_IT-serena-high", "Serena (slower, cleaner)", "CC-BY-4.0", 114),
    PiperVoice("es_ES-davefx-medium", "Dave", "CC0"),
    PiperVoice("es_ES-carlfm-medium", "Carl", "public domain"),
    PiperVoice("es_ES-sharvard-medium", "Sharvard", "CC-BY", 76),
    PiperVoice("fr_FR-siwis-medium", "Siwis", "CC-BY-4.0"),
    PiperVoice("fr_FR-gilles-low", "Gilles", "CC0"),
    PiperVoice("de_DE-thorsten-medium", "Thorsten", "CC0"),
    PiperVoice("de_DE-kerstin-medium", "Kerstin", "CC0"),
    PiperVoice("de_DE-thorsten-high", "Thorsten (slower, cleaner)", "CC0", 113),
    PiperVoice("pt_BR-faber-medium", "Faber (BR)", "CC0"),
    PiperVoice("pt_BR-cadu-medium", "Cadu (BR)", "CC0"),
    PiperVoice("pt_BR-jeff-medium", "Jeff (BR)", "CC0"),
    PiperVoice("pt_BR-edresson-medium", "Edresson (BR)", "CC-BY-4.0"),
)

_BY_ID: Dict[str, PiperVoice] = {voice.id: voice for voice in VOICES}


def find(voice_id: str) -> PiperVoice:
    """The voice of that name, or the first one: a typo must not leave her mute."""
    found = _BY_ID.get((voice_id or "").strip())
    if found is None:
        logger.error(f"no Piper voice {voice_id!r}; using {VOICES[0].id}.")
        return VOICES[0]
    return found
