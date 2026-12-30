# Languages

← [Back to README](../README.md) | [Configuration](configuration.md) | [TTS](modules/tts.md) | [STT](modules/stt.md)

---

## Two questions, two answers

Language is decided in two places, and they answer different questions.

**What she says** is decided per conversation, in the prompt: she answers in the
language she was written to. A message in Italian is answered in Italian even
when the line above it was English. One turn can answer several conversations at
once, so this cannot be a single global setting — a batch carrying a Telegram DM
in Italian and a Twitch line in English is answered correctly in each.

**What she reaches for when nobody has written to her** is `config.language`:
the idle monologue, a spontaneous line, narrating Minecraft to an empty room.
`auto` — the default — names no fallback. It is also the language of
[the dashboard](#the-dashboard).

**What she hears** is `config.stt_language`, set under Settings → Hearing. It
pins the transcriber on all three providers; `auto` — the default — lets it
detect on every turn.

```
config.stt_language ────► whisper_code() ──► the transcriber's language pin

config.language ──┬──► directive()   ──► the ## LANGUAGE block in the system prompt
                  │
                  ├──► write_in()    ──► what the diary, dreamer, profiler and
                  │                      handoff write their output in
                  │
                  └──► providers     ──► which voice engines can be used at all
```

---

## The dashboard

The interface is written in `config.language`. It changes as soon as the setting
is saved, with no reload, and on the first screen as soon as a language is
picked, before anything is saved. With `auto` it follows the browser. It exists
in [all the languages she can be set to](#supported); a browser set to any other
one shows English. Only the language in use is downloaded.

Every text lives in `src/web/frontend/src/i18n/`, one JSON file per language,
grouped by screen. English is the complete one, and a key another file lacks
falls back to it. What she says, what people wrote to her and what she remembers
are never translated.

The engine describes its settings, voices, presets and refusals in English. The
other files translate those under `engine`, by the name each has in the engine,
and refusals by the English sentence itself, with `{who}` where a word changes.
What nobody translated is shown in English: today the details and advice of the
doctor, the advice on call speed, the updater's own notes, and whatever a
provider answered.

**To add a language:** copy `en.json` to `<code>.json`, translate the values and
keep the keys, the `{placeholders}` and the `<tags>`; copy the `engine` part from
`it.json` and translate it too; then add a line for it to `FILES`
in `index.js`. `npm test` and `tests/test_dashboard_language.py` say what is
missing.

---

## `src/core/language.py`

One resolver. Nothing else parses a language code.

| Function | Returns |
|---|---|
| `resolve(raw)` | a supported code, or `AUTO` |
| `named(raw)` | the `Language`, or `None` for `AUTO` |
| `endonym(raw)` | what the language calls itself (`日本語`) |
| `whisper_code(raw)` | a code to pin a transcriber to, or `None` to detect |
| `options()` | `(code, label)` pairs for a menu, `AUTO` first |
| `directive(raw)` | the `## LANGUAGE` block for the system prompt |
| `speaks_first(raw)` | the line for a turn with nobody to mirror, or `""` |
| `write_in(raw)` | one line telling a background pass which language to write in |

`resolve` accepts a bare code (`it`), a regional tag (`it-IT`, `ja_JP`), an
endonym (`Italiano`, `日本語`) and the alias `jp` for `ja`. Anything it
cannot place resolves to `AUTO` rather than raising, so a typo in config.json
costs detection rather than her voice.

`whisper_code` returns `None` rather than the string `"auto"`: every transcriber
reads a missing language as "detect it" and rejects the literal.

### Supported

`en` `it` `ja` `es` `fr` `de` `pt` `zh` `ko`

Adding one is a row in `LANGUAGES` and [its texts for the dashboard](#the-dashboard), plus voices for it in
`src/modules/tts/providers.py` on any engine that can say it.

---

## Voice engines

An engine does not decide a language. `src/modules/tts/providers.py` holds one
`VoiceProvider` row per engine — its voices, the language each voice speaks, and
whatever else that engine needs to be told — and every caller asks it rather
than reading config fields directly.

| Function | Returns |
|---|---|
| `for_config(config)` | the engine this config selects |
| `voice_for(config)` | the `Voice` that will actually be used |
| `speaks(provider, code)` | whether it has any voice in that language |
| `for_language(code)` | the engines that can speak it |
| `voices_for(provider, code)` | its voices in that language |
| `plan_for_language(config, code)` | the config fields that would move it to that language |
| `warnings(config)` | what is wrong with this combination, in plain words |

`voice_for` returns the configured voice whenever one is set — a chosen voice is
never swapped for one the language implies. `plan_for_language` returns changes
rather than applying them: the setup's config plan
(`src/setup/config_plan.py`) writes them as part of an answer and the settings
API offers them as `suggested`.

| Engine | Languages |
|---|---|
| EdgeTTS | `en` `it` `ja` `es` `fr` `de` `pt` `zh` `ko` |
| Supertonic | `en` `it` `es` `fr` `de` `pt` `ja` `ko`, one voice for all of them |
| Kokoro | `en` `it` `es` `fr` `pt` |
| Piper | `en` `it` `es` `fr` `de` `pt` |
| Deepgram | `en` `it` `ja` `es` `fr` `de` |
| Gemini | all nine, one voice for all of them |
| ElevenLabs, Cartesia | their voices decide; no language is refused |
| Orpheus | `en` |
| `openai_compat` | whatever your server speaks |

`openai_compat` is your own server, so nothing here knows what its voices speak:
no language is refused and no voice is swapped. EdgeTTS has an open catalogue: any valid voice id works, and its language is
read from the locale in the id. The listed voices are a shortlist for the menus.

Kokoro and Orpheus have closed catalogues — only the listed ids exist. Kokoro's
v1.0 pack also holds Japanese, Chinese and Hindi voices, which are not listed:
its phonemiser, espeak-ng, reads a kanji out as the words "chinese letter" and
gets Mandarin tones wrong. An id that starts with `b` is read with British
phonemes, any other English one with American ones.

> An EdgeTTS voice given text outside its language returns no audio, not an
> accent. `warnings(config)` is surfaced by `POST /config`, by `make doctor` and
> in the log when the engine starts for exactly this reason. The setup wizard
> avoids the mismatch by offering only the engines and voices that speak the
> chosen language.

### Adding an engine

1. Extend `TTSInterface` in `src/modules/tts/`.
2. Add a `VoiceProvider` row to `providers.py` listing its voices and their
   languages.
3. Add a builder to `BUILDERS` in `factory.py`. It is handed the `Voice` to use.

The setup menus, the dashboard, the warnings and the diagnostic are all
generated from the row. `tests/test_tts_providers.py` fails if a row has no
builder, a builder has no row, or a row names a config field that does not exist.

---

## Transcribers

All of them resolve `config.stt_language` through `whisper_code` before it reaches a
provider, so the same config.json behaves identically on each. TinyASR, the default,
knows all nine. Two know fewer
languages than the table: Parakeet has the six European ones, SenseVoice has
English, Japanese, Chinese and Korean. Saving one of them with a language it does
not know is answered with a warning. Parakeet takes no pin: it always works the
language out from the sound. Local Whisper
additionally checks the code against the languages its build of whisper has,
falling back to detection with a warning.

A code outside the table (`el`, `nl`, `ru`) resolves to detection, not to a
pin, even when the transcriber knows it. The table is the one list of languages
this engine claims; adding a row to `LANGUAGES` makes that language pinnable.

### Pin or detect

A right pin beats detection; a wrong one is worse than none, because whisper
transcribes *into* the language it was told. Measured with
`tools/stt_bench.py` (synthesized Italian, clean, fan noise and a quiet far
mic, CPU int8):

| Model | Italian placed right, `auto` | CER `auto` | CER pinned `it` |
|---|---|---|---|
| `tiny` | 67–83% | 0.20–0.37 | 0.04–0.13 |
| `base` | 75–83% | 0.16–0.20 | 0.02–0.07 |
| `small` | 75–83% | 0.12–0.22 | 0.01–0.02 |

Turns under 1.2s were placed right about one time in three. A wrong answer is
not a nearby language: `Che hai detto?` came back as `キャイネット`. English
detects correctly almost always, which is why this does not show up on an
English call. Detection also costs time — a wrong-language decode trips
whisper's temperature fallback — so pinned turns are 17–43% faster (more on the bigger models).

### Short turns

Source: `src/modules/STT/heard.py`. Detection below ~1s of audio is unreliable and shared by all three
transcribers. `HeardLanguage` keeps the last reliable result and lends it to
turns too short to detect.

Constants:

| Constant | Value | Meaning |
|---|---|---|
| `MIN_DETECT_SECONDS` | `1.2` | minimum audio length trusted for detection |
| `HEARD_FOR_SECONDS` | `300.0` | TTL of the stored language |
| `CONFIDENT` | `0.85` | minimum detector confidence stored by `remember()` |

API: `pin_for(configured, seconds)`, `remember(reported, seconds,
probability)`, `borrowed` property.

| Condition | `language` sent to the provider |
|---|---|
| `config.stt_language` set | the configured pin |
| `seconds >= MIN_DETECT_SECONDS` or `seconds <= 0` (unknown) | `None` (detect), result stored if confidence `>= CONFIDENT` |
| short turn, valid entry in `borrowed` | the stored code |
| short turn, no valid entry | `None` (detect) |

Duration source: local provider uses decoded sample count; hosted providers
use the WAV header via `clip_seconds()` (unreadable header = `0.0` = treated
as long). Groq reports the detected language in `verbose_json` (name form,
e.g. `italian`, resolved via `resolve()`); a backend that reports nothing
never populates the store.

### `config_version`

Source: `src/core/config.py`. `CONFIG_VERSION = 1`, exposed as
`BrainConfig.config_version`. It says which meaning of the file's fields to read
it with. Bump it only when the meaning of an existing field changes; a new field
never needs it, since absent means default.

`load_from_file()` applies two rules to a `config.json`:

| The file | Read as |
|---|---|
| has no `config_version` and `language` is `"en"` | `language` `"auto"`, with a warning. Nothing is rewritten until the next save, which stamps `config_version: 1` |
| has no `stt_language` and `language` names a real language | `stt_language` set to the same code |

With `config_version` set, `"en"` is a pin like any other.

See [STT modules](modules/stt.md).

---

## Prompts

Every prompt in `data/prompts/` is editable and survives an update.

The system prompt is composed as **soul → language directive → operating manual
→ active skill sections**. The directive belongs in this cached half: it says to
mirror, which is true for the whole session, and a volatile line at the top of a
request costs the provider's prompt cache on every turn.

`directive()` returns the same block whatever `config.language` says. The
language she *opens* in is `speaks_first()`, added to the per-turn briefing only
on turns where no perception in the batch has an author. Whether anyone has
written to her is something the loop knows, so it is stated rather than left for
the model to infer — the same reasoning as the `[WHERE YOU ARE]` block.

The shipped prompts are written in English and the directive carries the
language. To change her voice and register in another language, point
`soul_path` at your own file — the directive still applies.

### Placeholders

No prompt spells her name out. Available in every prompt file:

`{name}` `{pronouns}` `{subject}` `{object}` `{possessive}`

`{date}` (the day the pass is about) and `{language}` are additionally substituted in `diary.md` and
`dreamer.md`.

`tests/test_prompt_language.py` fails if a shipped prompt hardcodes the default
name.

### Background passes

The diary, the dreamer, the person profiler and the context handoff read a
conversation and write facts into memory, which are then injected back into her
context by retrieval. Each is given `write_in(config.language)` so what it
stores is in the same language as the conversation it came from.

| Pass | Prompt |
|---|---|
| Diary | `data/prompts/diary.md` |
| Dreamer | `data/prompts/dreamer.md` |
| What is open with people | `data/prompts/matters.md` |
| Person profiler | `PERSON_PROMPT` in `src/core/memory/profiler.py` |
| Context handoff | `HANDOFF_SYSTEM` in `src/core/mind/handoff.py` |

---

## Scripts written without spaces

Japanese and Chinese separate neither words nor sentences the way a European
language does. `src/utils/text_utils.py` holds what the rest of the engine needs
to know about that:

| Function | Used by |
|---|---|
| `sentences(text)` | speech chunking and written-message splitting, so both agree on where a sentence ends |
| `display_width(text)` | anything with a length budget — a kana occupies two columns |
| `wrap_to_width(text, width)` | the caption box, which breaks mid-run where there is no space to break on |
| `written_without_spaces(text)` | deciding whether "leave the long word whole" applies |
| `CJK` | the character ranges, for anything matching against them |

`SENTENCE_END` treats `。！？` as terminators that need no following space,
alongside `. ! ? …` which do.

The attention gate (`src/utils/text_match.py`) matches trigger words on a
boundary that a kana or a kanji satisfies, so `ベアちゃん` matches `ベア` while
`beautiful` still does not match `bea`.
