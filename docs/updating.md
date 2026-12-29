# Updating

← [Back to README](../README.md) | [Setup →](setup.md) | [Configuration →](configuration.md)

---

## Why `git pull` is not the update command

The files under `data/prompts/` are tracked by git *and* meant to be edited by
the person running the engine:

| File | Read by | What an edit means |
|---|---|---|
| `soul.md` | every context, via `persona_store` | prose the user wrote; the character |
| `operating.md` | the mind, as the operating manual | how she answers, how perception is phrased |
| `speak.md` | the speak skill, while she has a voice | the speak tool, moods, direction |
| `chat.md` | fallback when the operating manual is absent | legacy system prompt |
| `monologue.md` | the monologue skill | what she says into silence |
| `minecraft.md` | the Minecraft skill | how she plays: acting and talking, people, the survival guide |
| `diary.md` | the diary writer | how a conversation becomes a diary page |
| `dreamer.md` | the dreamer | how a day is consolidated at night |
| `matters.md` | the dream's pass over open matters | what counts as open with someone, and as settled |

`soul.md` is content and `operating.md` is machinery, but both ship with the
repository and both keep changing upstream. That combination is what breaks a
plain pull: git either refuses the merge, or writes `<<<<<<<` conflict markers
into a file that `src/utils/prompts.py:load_text` will read verbatim into a
system prompt on the next turn. The second outcome is silent — she simply starts
behaving strangely.

Everything else a user owns is already outside git: `.env`, `config.json`,
`data/bea.db`, `data/conversations/`, `data/models/`, `data/clips/` are all
ignored, and `BrainConfig.load_from_file` deep-merges `config.json` over the
dataclass defaults, so settings added upstream appear without migration. The
updater exists for the prompts, and for the rebuild steps a pull leaves undone.

There are two commands, one engine: `bea --update` for an install that runs on
this machine, and `make docker-update` for one that runs [in Docker](#in-docker).
The merge, the backup and the refusals are the same code.

---

## The state a file can be in

```
                 │ upstream unchanged │ upstream changed
 ────────────────┼────────────────────┼──────────────────
  user untouched │ nothing to do      │ git updates it
  user edited    │ keep theirs        │ three-way merge
```

The bottom-right cell is the whole feature. Both naive answers are wrong: taking
upstream discards the character someone wrote, keeping the local copy freezes
`operating.md` at whatever it was the first time it was touched, so the engine's
own instructions stop improving while the engine does not.

`src/core/update/reconcile.py` runs `git merge-file` per file with three inputs —
the user's version, the version it was based on, the new version — and produces
one of five outcomes:

| Outcome | Meaning | Base advances |
|---|---|---|
| `untouched` | the local edit is byte-identical to the new version | yes |
| `kept` | upstream did not change this file | yes |
| `merged` | both sides changed, disjoint regions, combined | yes |
| `conflict` | both sides changed overlapping lines | **no** |
| `removed` | upstream deleted the file; the local copy stands | no |

### The conflict rule

On `conflict` the user's file is written back byte-for-byte and the new version
is written beside it as `<name>.new`. Conflict markers are never written into a
prompt — a marker in `soul.md` is not a merge to resolve later, it is a system
prompt containing garbage.

`.new` is tool-owned: regenerated on every update, overwritten rather than
accumulated, deleted the moment the file stops conflicting or a decision is
recorded. It is always reproducible with `git show HEAD:<path>`, so nothing is
lost by replacing it.

---

## The base map

A three-way merge needs a base, and the base is **not** `HEAD`. If an update
conflicts and nobody resolves it, that file is still built on the revision from
before that update. Merging the next update from the new `HEAD` would present
the changes the user never took as deletions the user made, and drop them for
good — the second time, silently.

Git cannot supply this: to git the file is simply modified. So it is recorded in
`data/.prompt_base.json` (untracked):

```json
{ "format": 1, "bases": { "data/prompts/operating.md": "a1b2c3…" } }
```

Rules, in `runner._base_for` and `reconcile`:

* recorded → use it
* no record, no `.new` beside the file → the pre-merge `HEAD`. A checkout nobody
  has updated holds files that came out of the commit it sits on, so that commit
  *is* the base. Without this, the first update of every install would conflict.
* no record, `.new` present → refuse to merge. A pending conflict is on disk, we
  do not know what it was based on, and guessing `HEAD` is the data loss above.
* on conflict the base is rewritten unchanged, not omitted — an absent entry
  would later be read as "based on whatever `HEAD` is now".

The base also advances on an explicit resolution, which is the only place a
human decides instead of the merge. Without that endpoint, someone who
reconciles by hand leaves no trace, and the next update replays changes their
file already contains.

---

## The run

`src/core/update/runner.py:apply`. Seven steps, named once in `STEPS` and
rendered by both the terminal and the dashboard.

| Step | Does | Refuses when |
|---|---|---|
| `preflight` | recovers an interrupted run, classifies local changes | a folder that is not hers, run from inside a container, **any modified tracked file outside `data/prompts/` — except the generated lockfiles and the legacy whitelist, which are handled, not refused** |
| `download` | `fetch` (un-shallowing a `--depth 1` clone first), resolves the target | the target is not a descendant of `HEAD` — a diverged checkout is reported, never rewritten |
| `backup` | snapshots edited prompts, `config.json`, `.env` and the database; opens the journal | — |
| `apply` | re-reads the prompts, `checkout HEAD -- data/prompts`, `merge --ff-only` | a prompt changed between the first read and this one |
| `reconcile` | three-way merge per file, writes the base map, closes the journal | — |
| `dependencies` | `uv sync`, when `uv.lock` or `pyproject.toml` changed | `uv` not on PATH — reported, run continues |
| `dashboard`, `discord bot` | the dashboard: downloads the build of the new sources, or builds it here; the bot: `npm ci`; each when it changed | nothing to download and no Node.js to be had — reported, run continues |

The target is the tracking branch (`@{u}`), falling back to `origin/main`. The
merge is `--ff-only`: there is no scenario in which the updater creates a merge
commit in somebody's install.

The last two steps can fail without failing the run. Rolling back a successful
fast-forward because a page could not be built would trade a small problem for a large
one, so the report says which steps ran and the exit code is non-zero.
`src/web/frontend/dist/` is gitignored, so **skipping the rebuild leaves the old
dashboard on screen** — that is why a failure there is reported loudly rather
than ignored, and why `bea --web` tries again when she starts.

On Windows, `uv sync` reinstalling the project has to replace
`.venv\Scripts\bea.exe` — the launcher the update itself is running from, which
Windows will not let anyone delete. The `dependencies` step renames it to
`bea.exe.<pid>.old` first (renaming a running executable is allowed), and puts
it back if the sync failed or wrote no new one. Leftover `.old` copies are
removed at the start of the next sync.

An update started from the dashboard on Windows does not run `uv sync` at all:
the server has its native modules (`.pyd`) open, and renaming the launcher
does not free those. The step is reported as skipped, the report carries
`dependencies_on_restart: true`, and the restart banner says to close her and
start her with `uv run bea --web`, which syncs before anything is loaded.

### Copies that are not a clone

Every install outside Docker can update, however it got there. `adopt.py` and the
`apply` step give a copy what it lacks:

* **A zip** has no `.git`. The first check downloads the history, finds the commit
  the files came from by comparing their contents, and leaves an ordinary checkout
  on `main`. Only `.git` is written. When two commits fit equally well the older
  one is the base: too old merges a change twice, too new loses one.
* **No `origin`**: the published repository is added.
* **A detached HEAD**, such as a clone of one release: `main` is put where `HEAD`
  is. A local `main` with commits of its own is reported instead.

### Refusals

Local modifications to tracked files outside `data/prompts/` abort the run with
the list. The updater merges prose, not source: if someone has patched the
engine, that is their patch to reconcile.

Three paths are handled instead of refused:

* **The lockfiles** (`src/web/frontend/package-lock.json`,
  `src/core/skills/voice/bot/package-lock.json`). `npm install` rewrites a
  lockfile on its own — a newer compatible version under a `^` range, a
  different npm version, or platform-specific optional deps — so a dirty
  lockfile after a plain install is the normal case. The updater takes the new
  upstream copy, always, and rebuilds with `npm ci`, which installs exactly
  what the lockfile says and never rewrites it. A rebuild therefore leaves no
  local changes behind for the next update to trip over.
* **`uv.lock`**, as long as `pyproject.toml` is untouched. `uv` writes the address
  of the package index into it, so a machine behind a mirror has every line
  changed. With `pyproject.toml` changed too, somebody added a package, and both
  are refused as theirs.
* **The legacy whitelist** (`src/core/skills/voice/bot/whitelist.json`). A
  whitelist in the source tree reads as local changes. It is stashed before the fast-forward and migrated to the
  untracked `data/discord_whitelist.json` after it — kept, not discarded. When
  the run bails out before merging, it is put back where it was.

### Interruption

`data/.update.journal.json` records the phase before it starts and is deleted on
success. Only `reset`, `merge` and `reconcile` leave the working copy holding
something the user did not write; finding a journal in one of those phases makes
the next run restore the snapshot before doing anything else. When the code had
already moved, the next run also merges the restored prompts from the bases the
journal recorded: without that, files built on the old revision would sit on the
new one with nothing saying so. A crash anywhere else left the files alone and
only the journal is cleared.

### Concurrency

`data/.update.lock` is created with `O_EXCL`, carries the pid and the source
(`cli` / `dashboard`), and expires by age after 45 minutes. Liveness is
deliberately not checked: `os.kill(pid, 0)` does not probe on Windows, it
terminates.

Two narrower races are handled in the run itself:

* **A prompt saved mid-update.** The dashboard can write `soul.md` at any moment,
  including between the updater reading it and handing the path to
  `git checkout`. The contents are re-read immediately before the reset and the
  run aborts if anything drifted.
* **A torn read.** `persona_store.SoulFile.write` and every write the updater
  makes go through `src/utils/files.py:atomic_write_text` (temp file in the same
  directory, `os.replace`), so a reader sees the old file or the new one, never
  a truncated one. Windows refuses the swap while another handle has the file
  open, and refuses readers while the swap lands, so on Windows both sides retry
  a `PermissionError` for up to a second: the write in `atomic_write_text`, the
  read in `files.read_text`, which every reader of these files goes through.

A check that runs while the lock is held skips the fetch rather than reading
refs another process is rewriting.

---

## Entry points

```bash
make update                        # uv run bea --update
uv run bea --update --no-rebuild   # git half only
uv run bea update                  # the same, as a command
```

`--update` is dispatched in `src/cli.py` before the engine is imported, like
`--setup` and `--doctor`: it exists to repair the tree everything else is
imported from.

### HTTP

In `src/web/routers/updates.py`, mounted before the SPA catch-all. They sit
behind the same [sign-in](web/api.md#who-may-call) as the rest of the API.

| Endpoint | Notes |
|---|---|
| `GET /update?force=` | availability, `can_apply`, in Docker the `command` to run, `needs_password`, pending reviews, the live run. A check is cached for 30 minutes |
| `POST /update/check` | forces a fetch |
| `POST /update/apply` | 202, runs on a worker thread. 409 while one is running, 403 when not allowed |
| `GET /update/run` | step-by-step progress, then the finished report |
| `GET /update/reviews` | files carrying a `.new` |
| `GET /update/reviews/{name}` | both versions, for the diff view |
| `POST /update/reviews/{name}` | `{"choice": "mine" \| "theirs"}`: records the base, clears the `.new`, reloads the config |

`{name}` is matched against the files the updater flagged; a name from the
browser is never joined onto a path.

`POST /update/apply` runs code, so it has its own gate. On a server reachable
only from this machine it needs nothing more. While she is
[exposed](security/online.md) it is off unless the environment sets
`BEA_ALLOW_REMOTE_UPDATE=1`, and then both applying and settling a conflict ask
for the password again, sent in the body as `password`.

```json
"updates": { "check": true, "allow_web_apply": true }
```

`check: false` stops the dashboard from reaching the remote, which is the one
the copy was cloned from. `allow_web_apply: false` closes `POST /update/apply`
without affecting `make update`. Neither can be written over HTTP.

---

## Files on disk

| Path | Lifetime |
|---|---|
| `data/.prompt_base.json` | permanent; losing it costs one manual reconciliation |
| `data/director_payout.json` | while a prediction waits to be confirmed on the dashboard |
| `data/discord_whitelist.json` | permanent; the discord whitelist, untracked so it never blocks an update |
| `data/prompts/*.new` | until the conflict is settled |
| `data/.backups/<utc-stamp>/` | last 8 runs: edited prompts, `config.json`, `.env`, `data/bea.db`, and a `manifest.json` with the base sha |
| `data/.update.lock` | duration of a run, or 45 minutes |
| `data/.update.journal.json` | duration of a run |
| `data/.docker-update.json` | in Docker, until the update is finished or undone |
| `data/.docker-update.log` | in Docker, the output of the last update |
| `data/.backups/<stamp>/after/` | in Docker, what an update that was undone had left |

The database is copied with the SQLite backup API rather than `cp`: the engine
holds it open in WAL mode, so the file on disk is missing whatever is still in
the log.

---

## In Docker

```bash
make docker-update
```

Run it in her folder, on the machine Docker runs on, as the user who owns the
folder. Without `make` it is `./tools/docker-update.sh`, which also takes the
[options](#options).

The code is in the image, the container is read-only and has no git, and the
prompts are in `./data/prompts` of the checkout. So everything happens on the
host, in `src/core/update/docker.py`. Docker's socket is never mounted in the
container: whoever holds it owns the host. The dashboard's Maintenance screen
says whether there is a new version and shows the command to copy, nothing else.

### What the host needs

git, Docker with the compose plugin, and Python 3.9 or newer. The command uses
the standard library alone, so there is nothing to install for it: the `python3`
a server already has is enough. Without one it uses `uv`, which downloads its
own. When something is missing, it says what, with the command that installs it,
and changes nothing. On Windows, run it inside WSL.

### What happens

| Step | Does | When it fails |
|---|---|---|
| checks | the container, the compose files, who owns the folder | nothing changed |
| download | `git fetch` | nothing changed, nothing is built |
| backup | edited prompts, `state/`, the database through SQLite's backup API. Every copy has to succeed | nothing changed |
| code and prompts | the fast-forward and the three-way merge described above | nothing is built. The build starts only if the checkout is exactly at the expected revision |
| build | the new image, while the old version keeps running. The image must hold the version of the checkout | code and prompts go back. She never stopped |
| restart | stops her, copies the database and `state/` again now that nobody writes to them, starts the new image | goes back |
| health | waits for the container's health check, 6 minutes at most | goes back |

The build takes minutes, and during it the old version runs beside the merged
prompts. She reads her soul and the operating manual when she starts, and the
diary, dreamer and some skill prompts when she uses them.

If she was not running, the image is built and she is left stopped.

### Going back

When the new version does not become healthy, the command puts back, by itself:

* **the image** she was running, kept under the name `projectbea-rollback:<project>`.
  It stays there until the next update;
* **the checkout**, on the revision it was on, and **the prompts** as they were.
  The merged ones are in `data/.backups/<stamp>/after/`, and a prompt edited
  during the update is named in the report;
* **`state/`**, if the new version changed a file in it;
* **the database**, only if its tables changed.

It then waits for the old version to be healthy, says which one she is on, and
exits with an error. What the new version printed is in
`data/.backups/<stamp>/new-version.log`.

**The database.** A new version changes the tables when it starts, and the old
one may not be able to read the result. The updater compares the tables with
those in the copy taken just before the restart. If they are the same, the
database is left alone and nothing is lost. If they differ, that copy goes back
in place: she keeps everything she was told until the restart, and loses what the
new version wrote in the minutes it was failing. The changed database is kept in
`data/.backups/<stamp>/after/data/`.

This happens only when an update fails. Nothing goes back once the new version
has been healthy.

### Interrupted

Running the command again is always safe. `data/.docker-update.json` records how
far it got before each step:

* before the code moved, the next run starts over;
* before the restart, the next run builds what is missing and carries on;
* during the restart, the next run finishes it, and goes back if she is not well;
* while going back, the next run finishes going back.

The way back always leads to where the first run started. A terminal that closes
does not stop the update: it goes on, and `data/.docker-update.log` has the
output. Two runs at the same time are refused.

### Your own Docker setup

The updater reads how she was started from her container and starts her the same
way: compose files, project name, user, and for `docker-compose.online.yml` the
domain and the owner's name. A variable of your own belongs in `.env` next to the
compose file, where every command finds it.

* **`docker-compose.override.yml`** is the place for your changes. It is not
  tracked by git and compose adds it by itself. Editing `docker-compose.yml`
  stops the update, like any other change to the engine. To let her use the
  speakers on Linux:

  ```yaml
  services:
    bea:
      devices: ["/dev/snd:/dev/snd"]
      group_add: [audio]
  ```

* **`docker-compose.online.yml`** does not read that file. Put changes in a file of
  your own and start her once with both, `-f docker-compose.online.yml -f
  my-changes.yml`. The updater then uses both.
* **Rootless Docker.** The user she runs as does not change, so what she writes
  stays yours. In a rootless install that is `BEA_UID=0 BEA_GID=0`, because root in
  the container is you on the host.
* **SELinux.** A label set in the override (`:z`, `:Z`, `security_opt`) stays as it
  is. The updater mounts nothing itself, and writes new files next to the old
  ones, where they take the same label.
* **`./data` must be the folder mounted on `/app/data`.** With another one, git would
  update prompts she does not read, so the command refuses.

### Settling a conflict

The dashboard cannot do it from inside the container. Edit your file with the
`.new` beside it in view, then say it is settled, or take the new version:

```bash
./tools/docker-update.sh --mine operating.md
```

```bash
./tools/docker-update.sh --theirs operating.md
```

`--theirs` keeps your text in `operating.md.bak`.

### Options

| Option | |
|---|---|
| `-f`, `--file` | a compose file, as in `docker compose -f`. Needed only when she never ran from it |
| `-p`, `--project-name` | the compose project, when two run from the same folder |
| `--timeout` | seconds the new version has to become healthy, 360 by default |
| `--root` | the folder she runs from, when the command is started from another checkout |

### A checkout that does not have the command

Run it once from a fresh copy, from inside her folder:

```bash
git clone --depth 1 https://github.com/emqnuele/projectBEA.git /tmp/bea-updater
```

```bash
/tmp/bea-updater/tools/docker-update.sh --root "$PWD"
```

After that, `make docker-update` is there.

---

## Without git

Most people who install her have no git, so the updater does not need it.
`open_repo` in `src/core/update/gitrepo.py` returns the git binary when there is
one and `src/core/update/gitless.py` when there is not. That answers the same
questions and performs the same two writes through
[dulwich](https://www.dulwich.io/), a library installed with her. The checkout is
an ordinary one either way: installing git later changes nothing.

On macOS `/usr/bin/git` exists even when git does not, and running it opens a
window that asks to install a gigabyte of tools. It counts as missing until
`xcode-select -p` answers.

---

## What it does not do

* **Restart her by itself.** The new code is on disk; the running process keeps
  the old one until someone presses *Restart her now*. That leaves through the
  ordinary shutdown, memory flush included, with exit code 75, on which the
  script behind her icon starts her again.
* **Merge anything outside `data/prompts/`.**
* **Rewrite history, stash, or create merge commits.** `git stash pop` writes
  conflict markers on collision, which is the one outcome forbidden here.
* **Run inside the container.** There the source tree is the image, and the
  image has no git. The host updates it: [In Docker](#in-docker).

---

## Version

`src/core/update/version.py` reads the installed package metadata and falls back
to `pyproject.toml`. `GET /status` carries it and the dashboard shows that value;
`bea version` prints it.
