#!/bin/sh
#
# Updates her when she runs in docker. Run it on the machine docker runs on:
#
#   make docker-update        or        ./tools/docker-update.sh
#
# It needs git, docker with the compose plugin, and a python 3.9 or newer, which
# may be uv's. What it does is in docs/updating.md and src/core/update/docker.py.

set -u

HERE=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd) || exit 1

missing=0
need() { printf '\n  %s\n' "$1" >&2; shift; for line in "$@"; do printf '      %s\n' "$line" >&2; done; missing=1; }

# how this machine installs a package
package() {
  if [ "$(uname -s)" = Darwin ]; then echo "brew install $1"
  elif command -v apt-get >/dev/null 2>&1; then echo "sudo apt-get install -y $1"
  elif command -v dnf >/dev/null 2>&1; then echo "sudo dnf install -y $1"
  elif command -v pacman >/dev/null 2>&1; then echo "sudo pacman -S $1"
  elif command -v zypper >/dev/null 2>&1; then echo "sudo zypper install $1"
  elif command -v apk >/dev/null 2>&1; then echo "sudo apk add $1"
  else echo "install $1 with your system's package manager"
  fi
}

command -v git >/dev/null 2>&1 || need "git is missing, and the new version arrives through it." "$(package git)"

if ! command -v docker >/dev/null 2>&1; then
  need "docker is missing." "curl -fsSL https://get.docker.com | sh"
elif ! docker compose version >/dev/null 2>&1; then
  need "docker has no compose plugin (the old docker-compose is not enough)." \
    "$(package docker-compose-plugin)" "https://docs.docker.com/compose/install/linux/"
elif ! said=$(docker info 2>&1 >/dev/null); then
  case "$said" in
    *"permission denied"*) need "This user may not use docker. Join its group, then sign out and in again:" \
      "sudo usermod -aG docker \$USER" ;;
    *) need "docker is not answering. Start it:" "sudo systemctl start docker     (or open Docker Desktop)" ;;
  esac
fi

PYTHON=
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
    "$candidate" -c 'import fcntl, sqlite3, sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
    PYTHON=$candidate
    break
  fi
done
if [ -z "$PYTHON" ] && ! command -v uv >/dev/null 2>&1; then
  need "python 3.9 or newer is missing. Either of these brings one:" \
    "$(package python3)" "curl -LsSf https://astral.sh/uv/install.sh | sh"
fi

[ "$missing" -eq 0 ] || { printf '\n  Nothing was changed. Run this again once that is done.\n\n' >&2; exit 1; }

# isolated from the folder it is typed in: with --root that folder holds an older copy of this code
RUN='import os, sys; sys.path.insert(0, os.environ["BEA_UPDATER"]); from src.core.update.docker import main; sys.exit(main())'
BEA_UPDATER=$HERE
export BEA_UPDATER

if [ -n "$PYTHON" ]; then
  exec "$PYTHON" -I -B -c "$RUN" "$@"
fi
exec uv run --no-project --python '>=3.9' python -I -B -c "$RUN" "$@"
