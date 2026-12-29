# The app

← [README](../README.md) · [Start here](start.md) · [Setup](setup.md)

---

Bea as a program: one file to download, a window of her own, an icon in the
tray. No terminal and no browser.

| Computer | File |
|---|---|
| Windows 10 or 11 | [Bea-Setup.exe](https://github.com/emqnuele/projectBEA/releases/download/desktop/Bea-Setup.exe) |
| Mac with Apple silicon, macOS 14 or newer | [Bea-mac.dmg](https://github.com/emqnuele/projectBEA/releases/download/desktop/Bea-mac.dmg) |
| Ubuntu, Debian and the like | [Bea-linux.deb](https://github.com/emqnuele/projectBEA/releases/download/desktop/Bea-linux.deb) |
| Any other Linux | [Bea-linux.AppImage](https://github.com/emqnuele/projectBEA/releases/download/desktop/Bea-linux.AppImage) |

Intel Macs are not supported: `onnxruntime`, which she runs on, has no build for
them any more.

## What it does

The app is a window, a tray icon and a copy of [`uv`](https://docs.astral.sh/uv/).
She is not inside it. The first time, it puts her in `projectBEA` in your home
folder, or in another one you choose, the same way the
[installer](setup.md#the-installer) does. From then on it starts her and shows
her dashboard.

- **Closing the window** leaves her on. Her icon brings the window back.
- **Turning her off** is in the menu of the tray icon, or in her page. The app
  waits for her to save what she was told, and then closes.
- **Updates** are hers: the *Update* button in her page
  ([how it works](updating.md)). The app does not update itself, and rarely needs
  to; a newer one is installed over the old one.
- **If the app crashes**, she notices, saves and stops.

**You already have her?** If she is in `projectBEA` in your home folder, the app
finds her there. If she is somewhere else, press *Change* on the first screen and
pick her folder. A version from before the app is updated first; what she
remembers and what you changed stay.

If she is already running, started from a terminal, the app shows that one, and
closing the app leaves it alone.

**Removing the app** does not remove her: delete the `projectBEA` folder for that.

## The warning the first time

The app is not signed with a paid certificate yet, so the system does not know
who made it.

- **Windows** says it protected your PC. Press **More info**, then **Run anyway**.
- **Mac** says it cannot verify it. Press **Done**, open **System Settings →
  Privacy & Security**, scroll down and press **Open Anyway**.
- **Linux** says nothing. The AppImage has to be allowed to run first:
  right click, **Properties**, **Executable as program**.

## When something goes wrong

The app says what, with a button to try again and one for the log. There are two:
`data/run/bea.log` in her folder is hers, and `app.log` is what happened before she
could write one. It is in `%APPDATA%\Bea`, `~/Library/Application Support/Bea` or
`~/.config/Bea`.

## Building it

It is in `desktop/`: Electron, with no framework. Node.js 22.12 or newer.

```bash
cd desktop
npm install
npm start          # from the sources
npm test
npm run dist       # the files for the system you are on, in desktop/dist
npm run e2e -- dist/linux-unpacked/bea-app
```

The last one installs her for real in a temporary folder and uses the packaged
app: first page, restart, turning off, a second start, a crash.

| Variable | Effect |
|---|---|
| `BEA_DIR` | her folder, instead of the remembered one |
| `BEA_REPO`, `BEA_BRANCH` | which of her to install, for forks and branches |

`.github/workflows/desktop.yml` builds and uses it on all three systems, and on
`main` publishes the files on the
[`desktop`](https://github.com/emqnuele/projectBEA/releases/tag/desktop) release.

The app starts her with `BEA_APP=1`. She answers with one json object a line on
stdout, and `stop` on her stdin, or its closing, turns her off
(`src/desktop.py`). Her dashboard gets nothing from the app: only the app's own
screens can talk to it, links to other sites open in the browser, and only her
page may ask for the microphone.

### Signing it

With these secrets in the repository the builds from `main` are signed, and the
warnings go away:

| Secret | What |
|---|---|
| `MAC_CERTIFICATE`, `MAC_CERTIFICATE_PASSWORD` | a *Developer ID Application* certificate, `.p12` in base64 |
| `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID` | for the notarization |
| `WIN_CERTIFICATE`, `WIN_CERTIFICATE_PASSWORD` | a code signing certificate, `.pfx` in base64 |
