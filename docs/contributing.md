# Contributing

ProjectBEA is one always-on consciousness that perceives, remembers, decides and
acts. Most of what makes it work is not the code in any one file. It is three
rules about how the files talk to each other. This page is those rules, and what
it takes to get a change merged.

← [README](../README.md) · [Architecture](architecture.md) · [Skills API](skills/overview.md)

---

## Where to start

If you are looking for something to pick up:

- **[good first issue](https://github.com/emqnuele/projectBEA/labels/good%20first%20issue)** for something scoped, where the surrounding code is already tested.
- **[help wanted](https://github.com/emqnuele/projectBEA/labels/help%20wanted)** for real work, with no hand-holding attached.

Issues carry an `area:` label: `area: attention`, `area: memory`,
`area: minecraft`, `area: skills`, `area: web/ui`, `area: llm/tts`,
`area: install`, `area: docs`. Pick the area you actually want to read.

The most useful contributions, in order:

1. **A new surface.** Extend `PlatformSkill` and she is on it. The roster,
   person cards and attention priorities come for free.
2. **A new TTS engine or LLM provider.** Both are one interface and one branch.
3. **A failing test for something she gets wrong.** A reproduction is worth more
   than a fix built on a guess.

## Issue first, or straight to a pull request

Open a pull request directly for anything local: a bug fix, a provider, a skill,
a docs correction, a test.

Open an issue first if the change touches how the system is put together:
anything that breaks one of the four invariants below, changes the on-disk
schema, changes `config.json`, or adds a dependency. Those are worth agreeing on
before you spend an evening on them.

---

## A working checkout

```bash
git clone https://github.com/emqnuele/projectBEA.git
cd projectBEA
uv sync          # or: make install
```

`uv` installs Python for you, so there is no pyenv step and no virtualenv to
activate by hand. Node is only needed if you are touching the dashboard or the
Discord bot: the dashboard build needs 20.19+ or 22.12+, and the bot's
dependencies need 22.12 or newer.

You do **not** need API keys to develop. The whole test suite runs without
network access, because every model client, surface and transport is faked.

```bash
make test        # uv run pytest -q
make lint        # uv run ruff check src tests
uvx pyright      # types: src stays at zero errors
```

In `src/web/frontend`:

```bash
npm test         # the page's pure logic; needs no npm install
npm run lint     # eslint; run npm ci first, old packages miss errors CI finds
npm run probe    # the 3D body on a real model, headless; needs npm ci and `make model`
```

In `desktop`, `npm test` checks what the app decides, with nothing to install.
[Building it](desktop.md#building-it) is only needed to change it.

All of these have to pass before a pull request can merge. CI
(`.github/workflows/ci.yml`) runs every one of them, plus the Python suite again
with `BEA_PERF=off` and again on Python 3.11 and 3.13, the oldest and newest supported, the
Discord bot's tests and a call end to end through the real bot.

---

## The four invariants

These hold the system together. Breaking one is the kind of change that needs an
issue first, not a surprise in a diff.

**One bus.** Every sense pushes `Perception` objects onto `PerceptionBus`, and
nothing gets a private channel into the consciousness. If a new surface needs to
reach her some other way, that is a design problem, not a shortcut.

**One mind.** There is a single always-on loop reading one frame per batch
from one sliding window. Written channels are read in the same frame and
answered with `send_message` — there is never a second consciousness. One
conversation gets one answer per turn: what a person says while she is already
answering them waits for the next batch rather than earning a second reply.

**One set of facts about what she can do.** The toolbox is assembled from the
live skills every time it is read, and a skill's prompt section may only name
tools that skill is arming right now. A prompt that offers a door the schema
does not have is a tool call she invents.

**One sink.** Everything she does leaves through the expression layer. That is
what makes it possible to answer "what did she actually do" by looking in one
place.

One more, smaller but load-bearing: the attention rules in
`src/core/attention/rules.py` are pure functions with no IO, because that is what
makes her behaviour testable. Keep them that way.

---

## Adding things

| What | How |
|---|---|
| **A new LLM provider** | One row in `src/modules/llm/providers.py` if it speaks Responses, Chat Completions or Anthropic Messages — plus its config fields, CLI flags and wizard entry |
| **A new TTS engine** | Implement `TTSInterface`, add its `VoiceProvider` row and its builder ([how](languages.md#adding-an-engine)), plus its CLI choice in `src/cli.py` |
| **A new skill** | Extend `Skill`, add it to `SKILL_CLASSES` in `src/core/brain.py` |
| **A new text platform** | Extend `PlatformSkill`, and the roster, person cards and attention priorities then work with no extra code |
| **A change to `data/prompts/soul.md`** | Update `SHIPPED_SOUL_SHA256` in `src/core/persona.py` to match. The test fails with the value to paste |
| **A new endpoint** | Put it in the router it belongs to under `src/web/routers/`, or add a module and list it in `routers/__init__.py`. Take the brain as `Depends(get_brain)` rather than reaching for it |
| **A new setting** | Declare it in `src/core/settings_schema.py`. The dashboard renders the schema, and the write path validates against it — a knob declared nowhere can still be saved, but nothing checks it |
| **A text on the dashboard** | Never in the component: a key in `src/web/frontend/src/i18n/en.json`, the same key in every other language file, and `t('screen.key')` where it is drawn. A test fails on a key one of them lacks |
| **A text the engine sends to the dashboard** (a setting, a voice engine, a preset) | Write it in English where it is declared, and its translation under `engine` in the other language files. `tests/test_dashboard_language.py` names what is missing |
| **A language for the dashboard** | One file beside `it.json`, and one line in `LANGUAGES` in `src/web/frontend/src/i18n/index.js` ([how](languages.md#the-dashboard)) |
| **A wait with a time limit** | `aio.wait_for` from `src/utils/aio.py`, never `asyncio.wait_for`. On Python 3.11 the latter drops a cancel that arrives in the same loop step as the answer, so a turn that was called off goes on. A test fails on any `asyncio.wait_for` in `src` |

[Skills Overview](skills/overview.md) has the full plugin API.

The soul hash is the one thing in this repository that has to be edited in two
places. It is what separates "still the character we ship" from "someone wrote
their own", and it cannot be derived at runtime: reading the live file compares
it to itself, a value in the database goes stale the next time an update changes
the file, and reading it out of git assumes a `.git` that a tarball install does
not have. So it travels with the code, and a test stops it drifting.

---

## Tests

New behaviour needs a test. The suite is not there for coverage, it is there
because this is a system with a lot of moving parts and no way to eyeball
whether a change made her worse.

Two things worth copying from the tests that already exist:

**Name the test after the behaviour, not the function.**
`test_what_the_mod_answers_at_once_waits_seconds_not_a_minute` says what would
be lost if it broke. `test_timeouts` would not.

**Fake at the boundary.** `FakeLLMClient`, `FakeExpression`, `FakeHistory` and
`RecordingEvents` already exist. Use them rather than reaching for a mocking
library. A fake that records what it was asked to do makes a much better
assertion than a call-count matcher.

---

## Pull requests

- **Every pull request must use the repository's template**
  (`.github/PULL_REQUEST_TEMPLATE.md`), with its headings kept as they are. A
  pull request that does not is not reviewed. The release draft is cut from its
  "What this changes" section.
- One change per pull request. A refactor and a feature in the same diff means
  neither can be reviewed properly.
- Say what breaks if the change is wrong. That is the most useful sentence in a
  description.
- If it changes what ships (`src/`, `data/`, dependencies, `config.example.json`),
  raise the version in `pyproject.toml` and run `uv lock`. Only the third
  number goes up (`2.6.0` to `2.6.1`), for a fix and for a new feature alike. The
  second goes up only after a major change and the first only after many of them,
  and only the maintainer decides when ([the rule](../AGENTS.md#versions)). CI refuses
  the pull request otherwise (`tools/version_bumped.py`); tests, CI and docs alone
  need no bump.
- Write "What this changes" for the people who will read the release: once a
  pull request that raised the version is merged, `tools/release_draft.py`
  drafts the release `bea-vX.Y.Z` from it, with the [app](desktop.md) for every
  system built and attached. A maintainer edits the draft and publishes it as the
  latest release, which is the one the download links give.
- A change made for speed or memory carries a before and an after, taken with the
  benchmarks in `tools/` on one machine ([how](performance.md)).
- If it changes behaviour someone might be relying on, update the docs in the
  same pull request. `docs/` is what the documentation site renders, so a stale
  page there is a stale page in public.

Commit messages are lowercase and say what was done, in a few words. Look at
`git log` for the shape.

---

## Licence

ProjectBEA is [AGPL-3.0-only](../LICENSE). A pull request is released under the
same licence once merged.

Code or data taken from another project needs a licence that can live inside
AGPL-3.0: MIT, BSD, Apache-2.0, LGPL and GPL-3.0 can; GPL-2.0-only and
non-commercial licences cannot. Keep its copyright notice and add it to
[NOTICE](../NOTICE).

---

## Reporting a bug

Include what you ran, what happened, and what you expected. If a model is
involved, say which provider and which model. Most surprising behaviour turns
out to be one specific model doing one specific thing.

**Do not open a public issue for a security problem.** See
[SECURITY.md](../SECURITY.md).
