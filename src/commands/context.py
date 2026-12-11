"""What every command is handed: the parsed flags, and where to act.

There are two places a change can go. When she is running with the dashboard,
it goes through her API, so the running engine applies it at once and nothing
it holds in memory overwrites it later. When she is not, it goes straight to
config.json and `.env`, validated by exactly the same rules, and takes effect
at the next start. `--live` and `--offline` pick one by force.
"""

from typing import Any, Dict, Optional

from src.commands import output
from src.commands.client import Engine, NotRunning


class Context:
    def __init__(self, args):
        self.args = args
        self._engine: Optional[Engine] = None
        self._config = None

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            self._engine = Engine(getattr(self.args, "url", None))
        return self._engine

    def live(self) -> bool:
        """Whether this command should act through the running engine."""
        if getattr(self.args, "offline", False):
            return False
        if getattr(self.args, "live", False):
            self.engine.require()
            return True
        return self.engine.running()

    def need_live(self, what: str) -> Engine:
        if getattr(self.args, "offline", False):
            raise NotRunning(f"{what} needs her running: drop --offline.")
        try:
            return self.engine.require()
        except NotRunning as e:
            raise NotRunning(f"{what} needs her running. {e}") from e

    # --- the files, for when she is not running -------------------------------

    def config(self):
        """config.json and `.env` as the engine would read them at start."""
        if self._config is None:
            from src.core.config import BrainConfig

            self._config = BrainConfig()
            if self._config.load_error:
                output.warn(f"config.json could not be read: {self._config.load_error}")
        return self._config

    def save_config(self) -> None:
        self.config().save_to_file()

    def offline_note(self) -> None:
        output.info("Saved to the files: it takes effect the next time she starts.")

    def public_config(self) -> Dict[str, Any]:
        if self.live():
            return self.engine.get("/config")
        return self.config().public_dict()
