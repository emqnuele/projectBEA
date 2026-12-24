# OBS Module

← [Back to README](../../README.md) | [Architecture](../architecture.md) | [Avatar →](avatar.md)

---

## Overview

`OBSController` is the WebSocket transport to OBS Studio: the connection and the
two kinds of source it can drive.

1. **Avatar source**: the file swapped by the `png` avatar backend.
2. **Text source**: the typewriter driven by the `obs` caption backend.

```
src/modules/obs/
└── obs_websocket.py    OBSController implementing OBSInterface
```

Which of the two are in use depends on the backends in `stage`; see the
[avatar module](avatar.md). The controller connects at startup whatever they
are, and with `model` or `vtube_studio` for the avatar and `stage` or `off` for
the caption it receives no requests.

---

## Configuration

| Field | Default | What it is |
|---|---|---|
| `obs_host` | `"localhost"` | OBS WebSocket host |
| `obs_port` | `4455` | OBS WebSocket port |
| `obs_password` | from `OBS_PASSWORD` | A secret, kept in `.env` |
| `obs_timeout` | `2.0` | Seconds one request may take |
| `obs_avatar_source` | `"BeaPNG"` | Source the `png` avatar swaps |
| `obs_source_type` | `"image"` | `image` or `media`, the kind of that source |
| `obs_text_source` | `"AIText"` | Text source the `obs` caption types into |

---

## Connection

```python
obs = OBSController(host="localhost", port=4455, password="...", source_name="BeaPNG", timeout=2.0)
obs.connect()
```

`obsws-python` is synchronous: every request is a send and a blocking receive.
The engine, the voice, the call and the dashboard share one event loop, so
`OBSController` never makes a request on it. One worker thread owns the socket;
`connect()` starts it and returns at once, and `set_image`, `set_media` and
`set_text` put a request on a table and return.

- **Latest wins.** The table holds one request per (source, field). A caption
  typed faster than OBS answers only sends its newest text; the first request
  for a key keeps its place in line, so different sources still update in the
  order they were asked for.
- **Timeout.** A request that takes longer than `obs_timeout` (2 s) is given up
  on. The library matches a reply to whatever it reads next rather than by id,
  so the socket is dropped and a new one opened; the requests still on the table
  go out on it. The failed request is sent once more on the new socket, unless a
  newer one for the same field replaced it; a second failure drops it.
- **Refusals.** When OBS answers with an error (a source that does not exist,
  say), the socket is still in step and is kept. The first refusal per source
  and field is logged as a warning, the rest are silent until the config reloads.
- **Reconnection.** A closed or unreachable OBS is retried every 3 s, doubling
  up to 30 s, with one warning per outage. Requests left on the table are sent
  once it answers, so the avatar shows the current picture when OBS comes up.
- `disconnect()` first waits up to `obs_timeout` (at most 1 s), while connected,
  for the requests already on the table, so the picture taken down and the
  caption cleared at shutdown reach OBS; then it stops the worker and drops the
  table.
- `connections` counts the sockets opened so far. The PNG avatar skips sending
  the picture OBS already has, and sends it again once this number changes.
- `ask(question)` is the one method that waits for an answer, without holding the
  loop: `await obs.ask(lambda client: client.send("GetSceneList", raw=True))`. It
  shares the worker's table, is never retried, and raises `OBSUnavailable` when OBS
  is closed, silent or says no. [Screen](../skills/screen.md) takes its pictures
  through it, and [Director](../skills/director.md) reads and switches scenes.
- `check()` opens a separate connection and reports whether OBS accepts it. It
  blocks up to the timeout, so only the dashboard's test endpoint (a threadpool
  handler) calls it.

---

## Source Types

Set `obs_source_type` in config:

| Value | OBS Source Type | Suitable for |
|---|---|---|
| `"image"` | Image Source | Static PNGs |
| `"media"` | Media Source (ffmpeg) | MP4, GIF, WebM |

**Image switch:**
```python
obs.set_image("data/pngs/angry/talking.png")
```

**Media switch:**
```python
obs.set_media("data/pngs/angry/talking.mp4")
```

---

## Typing Animation

`type_text()` writes a message character-by-character into the OBS text source, paginating if the message exceeds the visible area.

Cost: one `set_text` per character, each carrying the font block. The worker
collapses the ones OBS was too slow to take, but a fast OBS still receives one
request per character. The `stage` caption backend sends the line in one message
and animates it in the page; `tests/test_stage.py` asserts the difference. The
font of a text source is read once, on the worker, and cached.

**Parameters:**

| Parameter | `type_text` default | Set by the `obs` caption from (config default) |
|---|---|---|
| `text` | | the line |
| `source_name` | | `obs_text_source` (`AIText`) |
| `line_width` | 42 | `text_line_width` (40) |
| `max_lines` | 2 | `text_lines` (4) |
| `base_font_size` | 75 | `text_font_size` (75) |
| `min_font_size` | 20 | `text_min_font_size` (55) |
| `font_step` | 2 | `text_font_step` (2) |
| `typing_delay` | 0.03 s | `typing_delay` (0.03) |
| `min_page_duration` | 2.0 s | `text_min_duration` (2.0) |
| `speaking_rate` | 12 characters/s | not configurable; how long a page stays up to be read |

Returns the final font size used. `ObsTextCaption` (`src/modules/caption/obs_text.py`)
keeps it so it can clear the source at the size the text was actually typed at:
a long line shrinks to fit, and clearing at the configured size resizes the box
on screen. An empty `obs_text_source` turns the caption off.

The typing runs as its own asyncio task beside the playback, and
`Expression.interrupt()` cancels both on barge-in.

---

## Font Management

OBS text sources have their font settings stored in OBS. The controller reads the current font settings the first time it types to a given source, caches them, and then applies font-size changes per page. This avoids resetting user-configured font family/style.

---

## Avatar swap logic

This lives in `PngAvatar` (`src/modules/avatar/png.py`), behind the avatar port.
`Expression` asks for a mood and a state and never learns there is a file:

1. `show(mood, "talking")` before speaking.
2. `show(mood, "idle")` after.

An unknown mood falls back to `"neutral"`. The states `sleeping` and `listening`
use their own entry in `avatar_map` when there is one, and otherwise fall back to
the mood's image and log a warning. Full resolution order is in the
[avatar module](avatar.md).

---

## Hot Reload

`reload_config()` applies host, port, password, timeout and avatar source name
without a restart. A change of host, port or password drops the socket and the
worker opens a new one.
