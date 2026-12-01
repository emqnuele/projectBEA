"""Where the two files she writes about herself live.

Both default to the working directory. A container moves them into a volume: it
runs on a read-only filesystem, and a single mounted file cannot be replaced by
the rename that keeps a write from tearing.
"""

import os

CONFIG_FILE = os.getenv("BEA_CONFIG_FILE") or "config.json"
ENV_FILE = os.getenv("BEA_ENV_FILE") or ".env"
