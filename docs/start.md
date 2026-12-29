# Start here

You need a computer, an internet connection and about five minutes. You do not
need to know how to program, and nothing has to be installed first.

## 1. Install her

Download the file for your computer and open it:

- **Windows:** [Bea-Setup.exe](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-Setup.exe)
- **Mac with Apple silicon (M1 or newer):** [Bea-mac.dmg](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-mac.dmg).
- **Linux:** [Bea-linux.deb](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.deb)
  for Ubuntu and Debian, or the
  [AppImage](https://github.com/emqnuele/projectBEA/releases/latest/download/Bea-linux.AppImage)
  for the others.

**On a Mac, once.** Apple does not know who made the app, and refuses to open it
until you say so:

1. Drag Bea to **Applications**.
2. Press **Cmd + Space**, type `terminal` and press Enter. A window with text in it
   opens.
3. Copy this line, paste it there with **Cmd + V** and press **Enter**. It says
   nothing, and that means it worked:

```bash
xattr -dr com.apple.quarantine /Applications/Bea.app
```

**On Windows,** a blue window may say that Windows protected your PC. Press
**More info**, then **Run anyway**.

Now open Bea. Press **Install her** and wait a minute or two. When she is ready, the same window
shows her page.

She asks for no administrator password, and takes about 1.5 GB of disk.

## 2. Meet her

The page asks three things: the language, your name, and what she should think
with.

- **A key for an online service.** What most people choose, and the best she can
  be. Google gives one for free. The page takes you to where a key is made, and
  tells you if it does not work and why. A key is like a password: do not show it
  to anyone.
- **This computer.** Free and private, if you have
  [Ollama](https://ollama.com) and a strong enough computer.

Then you write to her, or press one of the first lines she suggests.

## 3. The next time

Click **her icon**.

Closing the window does not turn her off: she is still there when you come back.
To turn her off, press **Turn her off** at the bottom of the menu.

## What else she can do

- **Hear you.** Press the microphone under her. The first time, the page asks to
  download what she hears with.
- **Come to your Discord.** Open **Abilities → Discord** and paste one token; the
  page shows where it is, and invites her to your server for you.
  [More about Discord →](skills/discord.md)
- **Get better.** When there is a new version, the page shows *Update*. Press
  it, then **Install update**. What she remembers and what you changed stay.

## If something goes wrong

- **The installation stopped with an error.** Press **Try again**: it picks up
  where it stopped, and loses nothing.
- **You closed her page and cannot find it.** Click her icon.
- **She does not answer.** The conversation says why, with a button to fix it.
- **Something else.** **Maintenance**, under *Behind the scenes* in the menu, checks
  everything and says what is wrong in plain words.

To remove her, turn her off, uninstall the app and delete the `projectBEA` folder in
your home folder. That deletes everything she remembers too.

## Without the app

The same Bea can be installed from a terminal, and then opens in your browser.

**On Windows**

1. Press the **Start** button, type `powershell` and press Enter. A window with
   text in it opens.
2. Copy this line, click in that window, press **Ctrl + V**, then **Enter**:

```powershell
irm https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.ps1 | iex
```

**On a Mac**

1. Press **Cmd + Space**, type `terminal` and press Enter. A window with text in
   it opens.
2. Copy this line, click in that window, press **Cmd + V**, then **Enter**:

```bash
curl -LsSf https://raw.githubusercontent.com/emqnuele/projectBEA/main/install.sh | bash
```

**On Linux**, open a terminal and use the same line as on a Mac.

It takes a minute or two on a normal connection. When she is ready, your browser
opens on her page. You can close the window where you pasted: you will not need
it again. On Windows and on a Mac, keep the small one called *Bea* open while you
use her.
