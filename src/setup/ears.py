"""Fetches the ears she comes with, while she is being installed.

`tools/bootstrap.py` runs it after her packages: forty megabytes there are not
noticed, and the first time somebody talks to her she is ready. Failing costs
nothing, because she fetches them herself when she starts.
"""

import sys

from src.core.config import BrainConfig
from src.core.language import whisper_code
from src.setup.prefetch import ear_files


def main() -> int:
    try:
        config = BrainConfig()
        files = ear_files(config.stt_provider,
                          whisper_code(config.stt_language) or whisper_code(config.language))
        if files is not None:
            files.fetch()
    except Exception as e:
        print(f"her ears will be fetched when she starts: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
