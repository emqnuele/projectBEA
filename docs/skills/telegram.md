# Telegram Skill

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

Bea reads and answers Telegram — private chats and groups — as one more place
where she has conversations. It runs **in-process**: Telegram is text only, so
unlike Discord there is no second runtime to babysit.

```
src/core/skills/telegram/
├── surface.py    TelegramSkill: lifecycle, senses, one tool
└── handlers.py   pure extraction: is_bot_called, describe_message, display_name…
```

`TelegramSkill` extends [`PlatformSkill`](overview.md#two-shapes-of-skill). All
it owes is `platform = "telegram"`, an `Author` builder and `send_text` — the
roster, person cards and attention priorities work on top
of that with no Telegram-specific code, because they are keyed on `Author` and
`conversation_key`.

---

## The handlers decide nothing

`handlers.py` is deliberately thin. It extracts the text, works out whether Bea
was called, builds the identity and deposits a perception — then returns. The
attention gate decides whether she reacts; a scoped turn decides what she says.
A handler that reasons is a handler that duplicates the mind.

`is_bot_called()` is pure and tested against a table of cases rather than
against Telegram: `@username` mention, a reply to one of her messages, a trigger
word (fuzzy, whole-word), or a private chat where everything is for her.

---

## What she reads

Text and captions, and also photos, stickers, voice notes, video, video
messages, GIFs, audio and files. Commands and messages from other bots are
ignored, and so is whatever arrived while she was offline (polling starts with
`drop_pending_updates`).

- Anything that is not text is named for her: `[photo]`, `[sticker 🙂]`,
  `[file: notes.pdf]`, followed by the caption if there is one.
- A voice note is transcribed with the configured
  [STT provider](../modules/stt.md) and reaches her as `[voice note] …`
  (`transcribe_voice`). Without a provider it is only named.
- A photo, or an image sent as a file, is also sent to the model to look at. A
  photo goes in the largest size within 1280 px. If the model refuses images,
  pictures are only named from then on.

With `read_media` off she sees plain text messages only.

---

## How a message flows

```
telegram update
    └─ _on_message (thin)
          ├─ allowed chat?          allowed_chats, empty = every chat
          ├─ media                  named, transcribed or attached
          ├─ Author(platform="telegram", native_id=<user id>)
          ├─ is_dm / mentions_self / reply_to_self flags
          └─ bus.put(Perception(CHAT, conversation_key="telegram:<chat_id>"))
                  └─ attention gate annotates → the one frame of the one loop
```

Polling runs with `concurrent_updates(True)`: several chats are read at once and
land in the same batch. Bea answers one turn at a time, several chats in
parallel.

Replies go out through the humanizer — one line per message, with a typing pause
between them, quoting the message they answer when several people are talking. A
message that replies to another reaches her with what it quoted. She may answer with a reaction instead, unless `reactions` is off.

Typing takes longer than thinking, so her lines can still be on their way when
somebody answers. A message meant for her (a DM, a mention, a reply to her)
stops her: whatever she had not sent yet in that chat is dropped, and she is
told in the same turn which lines never went out. Lines from the room talking
among itself in a group do not stop her. When she writes while earlier lines
are still being typed, `send_message` tells her how many are ahead.

A message telegram does not take comes back to her as a failure, with the lines
that were not read. A chat id that is not a number is refused on the spot.

---

## Tools

| Tool | Where |
|---|---|
| `telegram_send_message(chat_id, text)` | the live loop — writing somewhere unprompted |
| `send_message(platform, channel, text)`, `react`, `say_nothing` | the one loop — answering where it arrived |

---

## Configuration

```json
"telegram": {
  "enabled": false,
  "owner_id": "",
  "allowed_chats": []
}
```

| Key | Default | Description |
|---|---|---|
| `enabled` | `false` | Whether she connects |
| `owner_id` | `""` | Your Telegram user id; messages from it count as the owner, which bypasses cooldown and quiet hours |
| `allowed_chats` | `[]` | Chat ids she may read. **Empty means every chat she is added to** |
| `group_salience` | `0.8` | How strongly an ordinary group message pulls at her attention. A DM pulls at `0.9` |
| `read_media` | `true` | Whether she sees anything besides plain text |
| `reactions` | `true` | Whether she may answer with an emoji instead of writing |
| `transcribe_voice` | `true` | Whether voice notes go through speech-to-text |

The bot token is read from `TELEGRAM_TOKEN` in `.env`. Typing it in the
dashboard writes it there, never into `config.json`; the skill picks a new token
up on restart.

Trigger words come from `attention.trigger_words`, not from this block — they
are the same names everywhere.

---

## Setup

1. Create a bot with [@BotFather](https://t.me/botfather) and copy the token.
2. Put `TELEGRAM_TOKEN` in `.env`, or enter it in the dashboard.
3. For groups, disable BotFather's privacy mode if you want her to read
   everything rather than only messages that mention her. With privacy mode on,
   saying her name in a group does not reach her; the log warns about it at
   start. Remove her from the group and add her back after changing it.
4. Toggle the skill on in the dashboard.
5. If she does not answer, run `uv run bea --doctor`: it says whether the token is
   there and whether Telegram takes it.
