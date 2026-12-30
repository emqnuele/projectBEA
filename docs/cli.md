# The command line

← [Back to README](../README.md) | [Configuration](configuration.md) | [Web API](web/api.md)

---

Settings, skills, memory, her days and chat are all reachable from a terminal. `bea help` lists the
commands, `bea help <command>` explains one.

```bash
uv run bea status                          # is she running, and how is she
uv run bea config set llm_provider groq    # change a setting
uv run bea secrets set groq_key            # store a key (asked hidden)
uv run bea skills enable telegram          # switch a platform on
uv run bea chat                            # talk to her
uv run bea logs -f                         # watch her think
```

Plain `uv run bea` and its flags (`--web`, `--setup`, `--doctor`...) start her
directly. A first word that names a command is a command.

## Running or stopped

Every command that changes something works either way, and picks for itself:

- **She is running with the dashboard**: the change goes through her own API,
  the same one the dashboard calls, so she applies it at once and the next save
  from the dashboard does not overwrite it.
- **She is stopped**: the change is checked by exactly the same rules and
  written to `config.json` (secrets to `.env`). It takes effect at the next start.

`--live` and `--offline` force one or the other. Talking to her, the event log,
the plan, her days, dreams and recall need her running.

She is found on her own: the dashboard writes `data/run/engine.json` while it
serves (`BEA_RUN_FILE` moves it), so `bea status` finds her on any `--port`. Another machine or address:
`--url http://host:port`, or `BEA_URL` in the environment.

## Signing in

When the dashboard asks for a password, so does the command line:

```bash
uv run bea login            # asks username and password, hidden
uv run bea whoami
uv run bea logout
```

The password is never stored. What is kept is the session she hands back, in
`~/.config/projectbea/cli.json` (`%APPDATA%\projectbea\cli.json` on Windows),
readable only by you, one per engine address (`XDG_CONFIG_HOME` and
`BEA_CLI_STATE` move it). With no account yet, `bea login`
creates it. In a script: `echo "$PASS" | bea login -u owner --password-stdin`.
At a terminal, a command that needs sign-in asks for it on the spot.

## The commands

| Command | What it does |
|---|---|
| `start`, `web` | Start her, without or with the dashboard. Every engine flag works after them: `bea web --port 9000` |
| `setup`, `doctor`, `update`, `install-node`, `reset-password` | The same as `--setup`, `--doctor`... |
| `status`, `open` | How she is right now; open the dashboard in the browser, signed in |
| `config` | `show [KEY] [--flat]`, `get KEY`, `set KEY VALUE [KEY VALUE...]`, `unset KEY...`, `sections`, `describe SECTION [--all]`, `edit [--force]`, `validate`, `path`. `edit` refuses while she is running, without `--force` |
| `secrets` | `list`, `set NAME [VALUE]`, `unset NAME`. Never printed back |
| `skills` | `list`, `enable NAME...`, `disable NAME...` |
| `presets` | `list`, `apply KEY [--voice V]` |
| `models` | `show`, `use PROVIDER [MODEL]`, `pool mind\|background [--add/--remove SPEC] [--clear]` |
| `persona` | `show [--soul]`, `set --name/--pronouns/--role/--trigger-words`, `soul [--edit\|--file F\|--stdin]` |
| `memory` | `overview`, `people [NAME]`, `roster`, `self`, `search QUERY`, `browse [diary\|conversation\|person]`, `save` |
| `chat [MESSAGE]` | One message, or a conversation when no message is given. `/stop` interrupts her |
| `interrupt` | Stop her mid-sentence |
| `logs` | Her event log; `-f` to follow, `-c thought -c tool` to filter |
| `days` | Her days, from dream to dream: `list`, `show ID`, `rename ID TITLE`, `delete ID` |
| `plan` | `show`, `directive TEXT`, `add TEXT [--detail]`, `done ID [--outcome]`, `drop ID [--outcome]`, `update ID [--text --detail --status --outcome]`, `remove ID`, `reset` |
| `dream` | `run`, `wake`, `list`, `show ID` |
| `usage` | Tokens and cost, `--hours N`, `--jobs` |
| `context` | Her context window |
| `minecraft` | `now`, `ask`, `stop` |
| `test` | Probe `llm`, `tts`, `obs`, `vts` (default: the first three) |
| `voices`, `audio` | The voices each engine offers (`--provider`, `--language`); the audio outputs of this machine |
| `login`, `logout`, `whoami` | Sign-in, see above |
| `version` | Which version this is |

## Keys

A key is written the way `config.json` nests it. For a skill, `skills.` can be
left out:

```bash
bea config set telegram.enabled true               # = skills.telegram.enabled
bea config set consciousness.idle_after 300
bea config set attention.quiet_hours '[2, 8]'      # lists and objects as JSON
bea config set tts_provider kokoro tts_voice if_sara
bea config unset consciousness.idle_after          # back to the default
```

A value is checked against what the setting declares (type, bounds, choices)
before anything is written, and a call with several keys saves all of them or
none. `bea config describe <section>` lists every setting of a section with
what it does; add `--all` for the advanced ones.

Secrets are refused by `config set` and pointed at `bea secrets`, so a key
never lands in `config.json` or in your shell history: `bea secrets set NAME`
without a value asks for it hidden.

## Scripts

`--json`, anywhere on the line, prints the data instead of tables. `-v` adds the
engine's log lines:

```bash
bea --json memory people | jq '.[].name'
bea config get llm_provider          # bare value, no formatting
bea status >/dev/null || bea web     # exit code 3: she is not running
```

Exit codes: `0` done, `1` refused or failed, `3` she is not running, `4` sign-in needed.
