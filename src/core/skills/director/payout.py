"""The winner she has named, until the owner says yes or no.

Kept on disk because the points are held on Twitch, not here: a restart must not
lose the question while the viewers still wait for its answer.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from src.utils.files import atomic_write_text, read_text
from src.utils.logger import get_logger

logger = get_logger("bea.skills.director")

PAYOUT_FILE = Path("data/director_payout.json")


class PayoutRefused(Exception):
    """The owner's answer changed nothing, and why."""


@dataclass(frozen=True)
class Payout:
    prediction_id: str
    question: str
    outcome_id: str
    outcome: str
    asked_at: float


def load() -> Optional[Payout]:
    try:
        return Payout(**json.loads(read_text(PAYOUT_FILE)))
    except FileNotFoundError:
        return None
    except (OSError, TypeError, ValueError) as e:
        logger.warning(f"Director: {PAYOUT_FILE} cannot be read, so nothing waits to be confirmed: {e}")
        return None


def save(payout: Optional[Payout]) -> None:
    try:
        if payout is None:
            PAYOUT_FILE.unlink(missing_ok=True)
        else:
            atomic_write_text(PAYOUT_FILE, json.dumps(asdict(payout)))
    except OSError as e:
        logger.error(f"Director: {PAYOUT_FILE} cannot be written, so a restart forgets it: {e}")
