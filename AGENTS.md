# Rules for agents

For whoever writes code here with an AI, and for the AI. The rest of the rules are
in [docs/contributing.md](docs/contributing.md), and they hold for agents too.

## Versions

The version is `FIRST.SECOND.THIRD`, in `pyproject.toml`.

- **Third number: always this one.** Fixes, notices, buttons, settings, new
  features: `2.32.6` becomes `2.32.7`.
- **Second number: only after a major change**, one that changes what she is or how
  she is used.
- **First number: only after many major changes.**

**Never raise the second or the first on your own.** Only the maintainer decides
that, by asking for it in words. If you think a change is major, say so in the pull
request and raise the third. "It is a new feature" is not a reason.

Raise it once for each pull request that changes what ships, then run `uv lock`.
Docs, tests, tools and CI alone raise nothing. `tools/version_bumped.py` checks all
of this on every pull request.
