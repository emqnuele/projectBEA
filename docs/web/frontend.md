# Frontend — the control room

← [Web API](api.md) | [Back to README](../../README.md)

---

## Overview

A React + Vite + Tailwind v4 single-page app, served by the brain from its own
origin. It is the control room for one always-on consciousness: what she is
doing right now, what she chose to care about, what she remembers, and what
today is for.

Design decisions worth knowing before changing anything:

- **Dark by default.** It runs at night, next to OBS. Light is a real second
  theme, not an afterthought.
- **Black and white, plus one hue.** Everything is neutral except a single
  accent, chosen by the operator in Settings › Appearance (`--accent-raw`,
  blue by default). It is reserved for one meaning: she is awake, speaking or
  acting. Nothing decorative may use it.
- **The event colours are a ladder, not a rainbow.** `--flux-out`, `--flux-think`,
  `--flux-act`, `--flux-tool` and `--flux-in` are all derived from the accent by
  mixing toward the neutral text colour, so importance reads as saturation and
  the badge beside them carries the kind. Red is the one exception, because
  failure has to be unmistakable. `FLUX` in `cn.js` carries one badge per
  category the engine publishes and `FILTERS` in `activity.js` one filter each;
  a category missing from either is invisible rather than obvious, so
  `test/flux.test.js` checks both against the list in `src/core/events.py`.
- **Pages load on demand, motion stays off the main thread.** `pages/index.js` splits
  every page into its own chunk (the shell shows a skeleton while one arrives),
  and `vite.config.js` keeps react and framer in their own vendor chunks so an
  update does not re-download them, and what every page shares in one. Looping icon states are CSS keyframes on
  `transform`/`opacity`, `CountUp` writes to its text node instead of
  re-rendering, and `MotionConfig reducedMotion="user"` makes framer honour the
  same `prefers-reduced-motion` the stylesheet already does.
- **One connection.** `BrainProvider` opens a single `EventSource` and polls the
  two snapshot endpoints (`/status` and `/overview`) in one place. Pages never
  fetch status themselves. Live
  `talk` messages from the same stream reach the companion through
  `subscribeTalk`. Lines that arrive together are drawn together
  (`lib/feed.js`), and a hidden tab polls less (`lib/poll.js`): `/status` every
  ten seconds, the rest not until the tab is looked at again.
- **Nothing is asked twice, and nobody waits for what was already here.** See
  [below](#what-is-kept-and-what-is-fetched-ahead).
- **Unsaved settings survive the page.** Only what changed is held
  (`lib/draft.js`) and put back over a freshly read config, with a mark beside
  Settings in the sidebar. `Ctrl S` / `⌘S` saves.
- **The tab says what she is doing.** Its title carries the page, and a mark
  while she thinks, speaks, sleeps or cannot be reached.
- **Nothing fails quietly.** Every request goes through `src/api.js`, which turns a
  failure into an `ApiError` that reaches a toast or an inline error.
- **No text lives in a component.** Each is a key in `i18n/en.json`, drawn with
  `t('screen.key')`, or `<Rich>` when a link or bold sits inside the sentence.
  Lists of labels outside a component use getters, so they follow a change of
  language. See [Languages](../languages.md#the-dashboard).
- **A model failure is said in plain words.** `lib/modelError.js` turns the
  provider's status and body into what happened, what to do and where to do it.
  The companion, the overview, the activity log and the checklist read from it,
  and the provider's own words stay one click away. The abilities page lists only
  what the abilities did, so a failed turn does not show up there.

---

## Sign-in

`AuthProvider` sits above every provider that talks to the brain. It asks
`/auth/session` once and draws the app, the sign-in screen (username and
password), or, on an exposed server with no owner, the screen that creates the
account and asks for the setup code. On a server only this machine can reach there
is no account at first: an `#open=` link is traded for a session, and a browser
without one is told to click her icon (`TicketPage`). A `401` from any request, other than a
refused sign-in, sends it back to ask again; the app below is unmounted, which
closes the event stream and stops every timer. A `403` never signs anybody out:
it is how a wrong password is answered where the session is still good.

With sign-in on, Settings › Access changes the password and signs out. The rest
applies only to an exposed server:

- Settings › Access shows the OBS link with its key. The link is copied without
  being shown, because the dashboard may be on stream.
- Installing an update or settling a prompt asks for the password, and is not
  offered at all unless the machine allows remote updates.

Secret fields are write-only (`StoredSecret`): an untouched box leaves the
stored key alone, typing replaces it, and forgetting one takes its own button.

The stage page reads `#key=` from its address, trades it for a cookie at
`POST /stage/session`, and does so again whenever its stream is refused.

## What is kept, and what is fetched ahead

- **A page starts from the last answer.** `api.js` keeps every read in memory
  (`lib/kept.js`). `useState(() => last(() => api.plan()) ?? null)` draws a page at once
  with what it said before, and the page asks again anyway: what it shows is old for one
  round trip. A new page that reads something should start the same way.
- **An answer that did not change is not sent.** Each carries an `ETag`; asked again, she
  says `304` and the page gets the same object back, so React draws nothing.
- **A write empties it all.** Any request that is not a read does, before and after, except
  the ones in `CHANGES_NOTHING`. So does signing out. Nothing is written to the disk.
- **A form is drawn before the fresh answer lands on it**, so what was typed meanwhile is
  put back over it (`touched` in `SchemaSection` and `PersonalitySection`).
- **Pages are sent for ahead** (`pages/index.js`): the one in the address beside the
  sign-in check, the others one at a time once the first is drawn, and any of them with its
  data when the mouse is over its link. Not with the browser's data saver on.
- **The build is compressed once** (`compress.js`), into `.br` and `.gz` files beside each
  script, and served with names that never go stale (`src/web/built.py`).

## What it costs while nobody looks

Each pane of glass blurs what is behind it again whenever anything moves, so a
small dot that pulses costs the graphics card the whole window. `lib/rest.js` tells
when nobody is looking: the window is behind another one, or untouched for 30 s.
Then the backdrop and the pulses that only say "alive" stand still, and go on from
the same place at the first move of the mouse. Anything that carries news (a new
event, a spinner, her thinking) keeps moving.

On a computer that cannot draw it, it stands still for good. `watchFrames` counts a
few frames now and then, and when most take longer than 28 ms twice in a row the backdrop and those pulses
stop until the window is closed: otherwise every click waits for them. A computer that
keeps up sees no difference.

## What the content security policy asks of the build

Scripts and fonts come from her own origin only. So there is no inline script
(the pre-paint theme is `public/theme.js`), the three typefaces are npm packages
bundled by vite, and `inlining.js` keeps the build from folding a font into the
stylesheet as a `data:` address. `test/page.test.js` holds all of it.

---

## File structure

```
src/web/frontend/
├── index.html                  theme colour, the pre-paint theme script
├── stage.html                  the OBS browser source's entry point
├── public/                     served as they are: icon, theme.js
├── vite.config.js              two entry points, vendor chunks
├── inlining.js                 what the build may inline
├── compress.js                 the compressed copies the build leaves
├── postcss.config.js           Tailwind v4 runs through @tailwindcss/postcss
├── eslint.config.js
├── test/                       node --test suites over the plain modules
├── probe/                      `npm run probe`: checks of the built stage page
└── src/
    ├── main.jsx                providers, backdrop, router
    ├── App.jsx                 routes
    ├── api.js                  fetch wrapper + every endpoint, one place, and what they last said
    ├── index.css               tokens, themes, the liquid-glass material
    ├── stage/                  the OBS browser source, no React
    ├── i18n/                   every text of the interface, one file per language
    ├── lib/
    │   ├── nav.js              every page and settings section: icon, docs page, related screens
    │   ├── wayfinding.js       where a path is: breadcrumb, one level up, settings search
    │   ├── links.js            the project's links: site, docs pages, the Minecraft mod
    │   ├── access.js           what the sign-in answers mean
    │   ├── cn.js               class joiner + the event-colour map (FLUX)
    │   ├── format.js           relative time, compact numbers, durations
    │   ├── modelError.js       what a model failure means, and where to fix it
    │   ├── lens.js             the displacement map behind each glass pane
    │   ├── springs.js          the three springs every motion uses
    │   ├── usage.js            token rows folded into bars, totals and rankings
    │   ├── activity.js         the event filters and their counts
    │   ├── kept.js · page.js   the answers kept in memory; a page that can be sent for ahead
    │   ├── feed.js · poll.js   batching the live feed, timers that rest when hidden
    │   ├── draft.js            settings edited and not saved yet, and the shortcut that saves them
    │   ├── update.js           which new version to offer, which was put off, the docker command
    │   ├── voice.js · takes.js voices, blends and ears as the pages show them; the studio's takes
    │   ├── days.js · title.js  what a day is called, the tab's title
    │   ├── memory.js           finding people by any name, sorting the roster, warmth, dates
    │   ├── director.js         the scenes to tick, what a payout puts at stake
    │   ├── dreams.js           reading a dream's record
    │   ├── diff.js             the prompt review's diff
    │   ├── budget.js           the context window's budget figures
    │   └── abilities.js · audioDevices.js · stageFrame.js
    ├── state/
    │   ├── AuthProvider.jsx    the gate: signed in, signing in, first run
    │   ├── BrainProvider.jsx   the single SSE + status/overview + controls
    │   ├── AppearanceProvider  theme and the liquid-glass parameters
    │   ├── ToastProvider.jsx   non-blocking feedback; a `sticky` one stays until it is answered
    │   ├── DialogProvider.jsx  confirmations only
    │   ├── UpdateProvider.jsx  is there a new version, and the run installing it
    │   ├── ConsoleProvider.jsx the Minecraft console, openable from any screen
    │   └── VoiceProvider.jsx   whether this window is where she is heard
    ├── layouts/AppShell.jsx    sidebar + status bar + outlet + ⌘K
    ├── components/
    │   ├── glass/              Glass surface, with its own lens filter
    │   ├── atmosphere/         the silk backdrop; vendor/ holds the React Bits shader it draws
    │   ├── motion/             CountUp, SplitText, Magnetic, Spotlight, rings
    │   ├── ui/                 controls, fields, feedback, Modal
    │   ├── abilities/          the presets panel
    │   ├── console/            the Minecraft cockpit
    │   ├── director/           the payout waiting for a yes, shown on every page
    │   ├── dreams/             a dream's report, steps, banner and watcher
    │   ├── maintenance/        the updater and the diagnostics, plus the prompt diff
    │   ├── activity/           a turn as a card, a line of the raw log
    │   └── AttentionFlux · Sidebar · TopBar · CommandPalette · StarAsk
    ├── companion/              the companion screen: pure logic beside its parts
    ├── pages/                  one component per route; memory/ and settings/ per section
    └── hooks/                  voice activity detection, the microphone session, dreams, media queries
```

---

## Routes

| Path | Screen |
|---|---|
| `/` | Waits for the brain, then enters on its own: the companion screen, or `/welcome` while she has no model to think with |
| `/welcome` | The first run, in two steps: her language and your name, then what she thinks with. A key is tried by using it the moment it is pasted. Also the way back when a key stops working |
| `/dashboard` | Overview (bento) |
| `/dashboard/companion` | Her and your own chat with her; `/dashboard/chat` redirects here |
| `/dashboard/days/:dayId` | One of her days, from dream to dream: the page she wrote about it, and every line said or thing that happened, all together or one conversation at a time. Read-only, to copy, with a link to the dream that went over it. The sidebar lists them |
| `/dashboard/plan` | Today's orders and objectives |
| `/dashboard/activity` | The attention chart (a bar for everything that reached her: its height is the pull, its colour what she did about it; click one to open its turn), then her turns: what she read, thought, did and said, with the reasons, the times and the cost. The raw event log is the other tab. Both can be filtered, searched, frozen, copied and saved to a file |
| `/dashboard/usage` | Tokens over 24 hours, 7 or 30 days, what they cost on OpenRouter, what they went on, what filled the prompts, and the dearest turns one by one |
| `/dashboard/memory` | Everything she remembers, editable. Seven sections, each its own address (`/dashboard/memory/:section`): `people` (her cards), `roster` (everyone met, sortable and filterable, noticed or forgotten in one click), `notebook` (every diary page, recap and note, searchable, rewritten or deleted line by line), `recall` (semantic search, with the same corrections), `herself` (self-lore, profile, live facts), `agenda` (what is coming up, what is still open with people, and her intentions: add, move, close) and `mind` (the live context window) |
| `/dashboard/memory/people/:personId` | One person, all of it: the card's facts, how she feels about them, every name and account, every note and diary line that names them, what they said to her, what she means to do with them. Merge another card in, add or remove a name, take a wrong account off |
| `/dashboard/dreams` · `/dashboard/dreams/:dreamId` | Every dream: what she went over, what she concluded, and each step of it, live while she sleeps. Without an id, the latest |
| `/dashboard/skills` | What she is for, and her abilities on and off |
| `/dashboard/skills/discord` | One paste, the bot's token, brings her to Discord: it shows where the token is, what she is doing meanwhile, and the link that invites her |
| `/dashboard/maintenance` | The updater, restarting her and turning her off, her icon for an install that has none, and the `--doctor` checks |
| `/dashboard/onboarding` | The open questions that draft her persona, one at a time; only the name is required. The draft can be refined by asking for a change, and is saved only when you accept it |
| `/dashboard/settings` | Every settings section with its icon, and a search that knows what each is about |
| `/dashboard/settings/:section` | `personality · mind · memory · dream · affect · engine · models · consciousness · attention · rhythm · speak · voice · hearing · stream · discord · telegram · twitch · youtube · world · screen · director · donations · web · access · appearance` |

Every screen is a real URL: refreshing keeps you where you were, and the back
button works.

## Finding your way

Nobody should need to have read the docs to use the dashboard.

- **The top bar says where you are**: the screen's icon and a breadcrumb
  (`Settings › Minecraft`), with a **Back** button on every screen but the
  overview. Back follows the history inside the dashboard and, when a page was
  opened directly, goes one level up instead (`lib/wayfinding.js`).
- **Docs** in the top bar opens the docs page about the screen you are on, not
  the docs home. Every page and settings section names its page in `lib/nav.js`.
- **Search** (`Ctrl K`, `⌘K`) is a visible field in the top bar. It finds pages,
  settings sections by what they are about ("obs", "api key", "modrinth"),
  actions, the docs, and first of all the screens that go with this one.
- **Settings has a front page** with every section and its icon, and a search;
  the side list has the same icons and a filter. Each section opens with what it
  is for, a "How this works" link to its docs page, the screens related to it
  (Minecraft: the newest mod on Modrinth, and where to turn it on), and ends
  with links to the previous and next section.
- **Nothing lives in one place only.** The Minecraft console opens from the
  Abilities card, from Settings › Minecraft and from the search, on any
  dashboard: it talks to the mod through `WS /minecraft/console`, never from the
  browser itself; "Get the mod"
  is on the Abilities card, in the Minecraft section and in the search. A
  sentence that names another screen links to it.

Settings sections are listed in `lib/nav.js` under five groups: who she is, how
she thinks, voice and stage, where she goes, and this dashboard. A wide window
shows them as a side list, a narrow one as a single menu. In Models, an empty
pool names the model it falls back to.

---

## The companion screen

Her stage on one side, the conversation on the other; on a phone, stage above and
conversation below, and the stage shrinks to a strip while you type. A button
hides the conversation altogether.

The conversation is the owner's chat with her and nothing else. It has no "new chat":
it goes on, day after day, and scrolling up brings back older lines. What she thinks,
says to a call or does in the game is in [Activity](#routes) and in the day.

- **Her body** is `/stage?view=companion` in a frame. With nothing to draw, the
  frame is replaced by a picker that can download the sample model and put it on
  stage ([what counts as a body](../modules/avatar.md)). In a frame narrower than
  it is tall the camera steps back instead of cropping her (`stage/framing.js`);
  the stream view is not affected. Here, and only here, it also draws less often and at a
  lower resolution on a computer that cannot keep up (`stage/pace.js`), so typing stays
  quick. The frame keeps the stage page's colour scheme,
  or the browser paints an opaque white backdrop behind her.
- **Text** appears while she writes it. A line that was interrupted shows what was
  heard and fades the rest; a line that produced no sound says so. Tools she ran
  and messages she sent elsewhere while answering appear as small collapsed notes.
- **Her voice** stays on the engine's speakers until you press *Hear her here*. It
  then plays in this window, on every page, until you hand it back. A browser only
  starts audio after a click, which is why it is never automatic. A short chime
  confirms the window has taken it. The control sits under her, never over her.
- **Talking** is either holding the microphone button (or Space when nothing else
  has focus), or hands-free. Talking over her to stop her is a separate switch,
  off by default, because without headphones the microphone hears the speakers.
  With [her voice off](../skills/speak.md) the control gives way to a link to
  turn it on, and she answers in writing.
- **The checklist** says what she needs to think, speak, hear and be seen. The
  model and the voice are only marked ready after a test you run. In an empty
  conversation it sits below the suggested openers, each of which sends on click.

A browser gives a page the microphone only on `localhost` or over https; opened by
address over the LAN, the screen says so and typing still works.

The logic that can be wrong without a browser lives in plain modules
(`companion/talk.js`, `voiceQueue.js`, `voicePlayer.js`, `pushToTalk.js`,
`readiness.js`, `work.js` and friends) and is tested with `node --test`.

---

## Liquid glass

Blur alone reads as frosted plastic. What makes a surface glass is that the
backdrop *bends* at its rim, the way the curled edge of a drop of water squeezes
what is just inside it.

- **One filter, on the pane itself.** A pane's whole effect is a single
  `backdrop-filter` on the element: its lens, then the frost. Nothing lives on a
  pseudo-element. That matters for animation: an ancestor that fades becomes the
  *backdrop root* of everything inside it, so a frost on `::before` had nothing to
  blur until the fade ended, and every dialog, page and toast opened clear and
  then snapped to glass. An element's own opacity never hides its own backdrop, so
  a pane that fades, fades as glass. **Fade the pane, never a wrapper around it**
  (`MotionGlass` exists for this); a wrapper may slide.
- **A lens per pane.** `lib/lens.js` draws a displacement map for one exact
  rounded rectangle: flat (neutral, `128`) in the middle, bending inward along the
  rim's normal with a convex squircle falloff. Inward means the filter only ever
  samples the pane's own backdrop, so the edge never smears or tears. `Glass`
  measures itself, caches the map by shape and puts it in its own SVG filter,
  referenced through `--lg-lens`.
- **Dispersion** is the same bend once per colour channel at slightly different
  strengths, screened back together. The map is still in the middle, so the
  fringe only ever shows at the rim.
- **Only Chromium draws it.** Safari parses `url()` in `backdrop-filter` and draws
  nothing, so the engine is named (`canRefract`) instead of asking `CSS.supports`.
  Elsewhere a pane is frost and rim light, which is still a working surface. The
  lens must come *before* the blur: Chromium drops the displacement of an SVG
  filter chained after one.
- **Materials.** `Glass` is the regular pane. `material="thick"` (and
  `.glass-thick`) is for whatever sits over content you are not reading right
  now: dialogs, the palette, the console, toasts, the unsaved-changes bar. The
  sidebar turns thick on its own below `lg`, where it is a drawer over the page.
  `Glass quiet` drops the lens for the many small tiles.
- **The rim** is a masked gradient ring on `::after`, brightest at the top left
  and faintly again at the bottom right. It costs no filter.
- **By the room there is.** Beside the open sidebar a pane is far narrower than the
  window, so what the top bar shows (`@container/bar`) and how many columns the
  settings cards take follow the width of the pane. The name of the page is the last
  thing to give way. Two variants cover little height: `short` (560px or less) and
  `sideways` (the same, and at least 600px wide: a phone on its side, not one held
  upright with the keyboard open).
- **Solid when asked.** With `prefers-reduced-transparency`, or no
  `backdrop-filter` at all, panes turn solid rather than see-through.

All of it is adjustable in **Settings › Appearance** (light, refraction, depth,
dispersion, frost, splay, colour lift) and persisted in `localStorage`, with a
single switch to turn refraction off entirely on a slow machine. **Splay** is
the width of the rim the lens bends.

The ground underneath is `Backdrop`: slow folds of silk, nearly neutral with a trace
of the accent, because glass needs something behind it worth bending. The shader is
**Silk** from [React Bits](https://reactbits.dev/backgrounds/silk), in
`components/atmosphere/vendor/` with its own licence (MIT + Commons Clause, see
`NOTICE`). Every pane blurs it again on each frame, so it is drawn at half the
resolution and at most 24 times a second, never follows the pointer, and stops while
nobody is looking (`lib/rest.js`). A scrim (`.backdrop-scrim`) keeps it calm under text
that sits on the ground itself. It can be turned off in **Settings › Appearance**.

---

## Laying things out

- **It has to fit in 320 px, in Italian.** Labels in other languages are longer: what
  sits side by side wraps (`flex-wrap`) and a name never breaks in the middle. Buttons
  and `Segmented` do this already.
- **Choices are `OptionCard`**: a name, a tag, a note, and a tick that always has its
  place. The welcome, the providers and the engines all use it.
- **Tabs that may not fit go in `ScrollRow`**, which fades the end with more in it.
- **Nothing shows only on hover.** A finger cannot hover: add `pointer-coarse:opacity-100`.
- **No text under 11 px.** `.eyebrow` is the small label over a group or a number.

---

## Motion

`framer-motion` throughout, plus small primitives in `components/motion`.

Every spring comes from `lib/springs.js`: `SNAP` for what follows the pointer
(the selection pill, a switch), `SETTLE` for rows and indicators, `SURFACE` for
whole surfaces arriving. All three are critically damped: nothing here is thrown,
so nothing overshoots. A surface enters and leaves along the same path
(`riseFrom`). Controls answer on press (`active:` at 75 ms) and do not hop on
hover. Switching theme cross-fades through a view transition where the browser
has one.
`prefers-reduced-motion` is honoured globally in `index.css` and checked again
inside `CountUp`, `Magnetic` and the backdrop, which would otherwise keep
animating through it.

---

## Development

```bash
cd src/web/frontend
npm ci
npm run dev      # vite on :5173, talking to the brain on :8000
npm test         # no dependencies needed: only plain modules are under test
npm run build    # emits dist/, which the FastAPI app serves
npm run lint     # eslint, after a fresh npm ci; CI fails on errors, not on warnings
```

`VITE_API_BASE` overrides the API origin. In production the dashboard is served
from the same origin as the API, so the base is empty.
