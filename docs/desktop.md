# The app

← [README](../README.md) · [Start here](start.md) · [Setup](setup.md)

---

Bea as a program: one file to download, a window of her own, an icon in the
tray. No terminal and no browser.

| Computer | File |
|---|---|
| Windows 10 or 11 | [Bea-Setup.exe](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-Setup.exe) |
| Mac with Apple silicon, macOS 14 or newer | [Bea-mac.dmg](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-mac.dmg) |
| Ubuntu, Debian and the like | [Bea-linux.deb](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.deb) |
| Any other Linux | [Bea-linux.AppImage](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.AppImage) |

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

**You already have her?** The app looks for her before it offers to install
anything: in your home folder, where the `bea` command of the terminal installer
says she is, and in *Desktop*, *Documents* and *Downloads*. It opens that very
folder, copies nothing and deletes nothing, so the terminal keeps working on the
same Bea. If there are several, you choose. If it finds none, press **I already have
her** and show it the folder; on a Mac this is also what makes it look in those three.

A version from before the app is updated first, where it is: what she remembers and
what you changed stay. She has to be off for that, and the app says so if she is not.

If she is already running, started from a terminal, the app shows that one, and
closing the app leaves it alone.

**Removing the app** does not remove her: delete the `projectBEA` folder for that.

## The first time you open it

The app is not signed: a certificate costs money every year, and this is a free
project. The system does not know who made it, and says so.

### On a Mac

macOS puts what is downloaded in quarantine, and does not open an app from there
unless Apple knows its author. Drag Bea to **Applications**, then take her out of
quarantine with this line in the Terminal:

```bash
xattr -dr com.apple.quarantine /Applications/Bea.app
```

It touches that one app and asks for no password. Do it again if you download the app
again; the updates she installs by herself do not need it.

Without the Terminal: try to open her, press **Done**, then **System Settings →
Privacy & Security**, scroll down and press **Open Anyway**.

### On Windows

If a blue window says that Windows protected your PC, press **More info**, then
**Run anyway**.

The setup asks nothing and opens her when it is done. Removing the app from the Windows
settings leaves her in her folder, with what she remembers.

### On Linux

The `.deb` opens with a double click. The AppImage has to be allowed to run first:
right click, **Properties**, **Executable as program**.

## While she installs

The bar is what she runs on coming down: how much of it is there, and which of the
big ones are still missing. A Mac downloads the most. It happens once, and if it is
interrupted it goes on from there. You can leave the window: the app tells you when
she is ready.

If you use `uv` already it may still download everything: each version of `uv` keeps
packages in its own way, and the app brings one of its own.

The app is in English until you give her a language: from its next start it speaks
that one. It knows all [the languages she can be set to](languages.md#supported).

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
npm run pictures   # what the installers show, after changing its pages
```

`e2e` installs her for real in a temporary folder and uses the packaged app: first page, restart, turning off, a second start, a crash.

What a Mac shows when the `.dmg` is opened is `build/dmg.html`, and the window of the
Windows setup is `build/windows/window.html`, put up by `build/installer.nsh`. When the
app is built by the workflow both are opened for real, the setup over the released one,
and photographed: the pictures are the `shots-` artifacts.

| Variable | Effect |
|---|---|
| `BEA_DIR` | her folder, instead of the remembered one |
| `BEA_REPO`, `BEA_BRANCH` | which of her to install, for forks and branches |

It is not built on pull requests, only its tests run there. A merge into `main` that
raises the version builds it on the three systems, uses it on each, and drafts the
release with the files in it (`.github/workflows/release.yml`). If one of them does
not build there is no draft. To try a branch, run the **Desktop app** workflow on it
by hand: the files are among its artifacts.

The links people have are `releases/latest/download/<name>`: they start the download
of the latest published release, so the names never change.

The app starts her with `BEA_APP=1`. She answers with one json object a line on
stdout, and `stop` on her stdin, or its closing, turns her off
(`src/desktop.py`). Her dashboard gets nothing from the app: only the app's own
screens can talk to it, links to other sites open in the browser, and only her
page may ask for the microphone.
