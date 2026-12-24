#!/usr/bin/env bash
#
# ProjectBEA installer for macOS and Linux.
#
#   curl -LsSf https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.sh | bash
#
# or, from a clone:  ./install.sh
#
# Installs uv if it is missing and hands over to tools/bootstrap.py, which
# downloads her, makes her icon and opens her in the browser. No git, no Node.js
# and no administrator password. The switches it takes are written there.

set -euo pipefail

BOLD=$'\033[1m'; DIM=$'\033[2m'; RED=$'\033[31m'; RESET=$'\033[0m'

die() { printf '\n  %s✗%s %s\n\n' "$RED" "$RESET" "$1" >&2; exit 1; }

BRANCH="${BEA_BRANCH:-main}"
RAW="${BEA_RAW:-https://raw.githubusercontent.com/emqnuele/projectBEA/$BRANCH}"

# the wordmark, in the one typeface a terminal has. `#` wherever the locale
# cannot promise the block character survives the trip to the screen
banner() {
  local ink='#'
  case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in
    *[Uu][Tt][Ff]-8*|*[Uu][Tt][Ff]8*) ink='█' ;;
  esac
  printf '%s' "$BOLD"
  # 66 columns; anything narrower gets the name on one line instead
  if [ "${COLUMNS:-$(tput cols 2>/dev/null || echo 80)}" -ge 70 ]; then
    sed "s/#/$ink/g" <<'ART'
  ####  ####   ###    ### #####  #### #####       ####  #####  ###
  #   # #   # #   #    #  #     #       #         #   # #     #   #
  ####  ####  #   #    #  ####  #       #         ####  ####  #####
  #     #  #  #   # #  #  #     #       #         #   # #     #   #
  #     #   #  ###   ##   #####  ####   #         ####  ##### #   #
ART
  else
    printf '  projectBEA\n'
  fi
  printf '%s  an AI persona engine%s\n' "$DIM" "$RESET"
  printf '%s  by emqnuele  ·  projectbea.emqnuele.dev  ·  emanuelefaraci.com%s\n' "$DIM" "$RESET"
}

banner

if ! command -v uv >/dev/null 2>&1; then
  # where it lands before a new terminal knows about it
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi
if ! command -v uv >/dev/null 2>&1; then
  printf '\n  ...  Installing uv, which looks after the rest\n'
  said="$(curl -LsSf https://astral.sh/uv/install.sh | sh 2>&1)" || die "uv could not be installed: $said"
  command -v uv >/dev/null 2>&1 || die "uv was installed but cannot be found. Open a new terminal and run this again."
fi

run() { uv run --quiet --no-project --python '>=3.11,<3.14' --with 'dulwich>=0.24' python "$@"; }

# piped from curl there is no clone yet; run from one there is
if [ -f "pyproject.toml" ] && grep -q 'name = "projectbea"' pyproject.toml 2>/dev/null; then
  run tools/bootstrap.py .
else
  script="$(mktemp -d)/bootstrap.py"
  trap 'rm -rf "$(dirname "$script")"' EXIT
  curl -LsSf "$RAW/tools/bootstrap.py" -o "$script" \
    || die "The installer could not be downloaded. Check the internet connection and run this again."
  # piped, this script is this shell's own input: a question would read the rest
  # of it instead of an answer
  if [ ! -t 0 ] && { : < /dev/tty; } 2>/dev/null; then
    run "$script" < /dev/tty
  else
    run "$script"
  fi
fi

# everything she can do, written down: https://projectbea.emqnuele.dev/docs
