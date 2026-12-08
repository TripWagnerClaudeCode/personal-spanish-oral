# Spanish Practice on a Mac

This guide installs the practice partner on a Mac. You run a few commands in Terminal once.
After that you open it with a double-click. You do not need to install anything first: the
setup offers to install the one tool it needs.

## What you need

- **An Apple Silicon Mac (M1 or later).** Check under Apple menu > About This Mac: "Chip"
  should say Apple M-something. Intel Macs are not supported: the pinned speech package
  (onnxruntime) has no Intel-Mac build.
- **macOS 14 Sonoma or later.** Some of the pinned packages are only built for macOS 14 and
  later.
- **About 3 GB of free disk space**, and internet during setup. After setup it works
  offline. Your voice and your scores never leave your Mac.
- **A headset with a microphone (strongly recommended)**, so the microphone does not hear your
  partner's voice through the speakers.

## Step 1: Get the files

Open Terminal: Applications > Utilities > Terminal, or press Command+Space, type `Terminal`
and press Return.

**With Git (easiest to update later).** On this project's GitHub page, click the green
**Code** button and copy the HTTPS address. Then:

```bash
cd ~
git clone <the address you copied> spanish-oral
cd spanish-oral
```

The first time you use `git`, macOS may offer to install the command line developer tools.
Click Install, then run the command again.

**With a ZIP.** Click **Code** > **Download ZIP**, unzip it (Safari usually does this for
you), move the folder to your home folder (in Finder: Go > Home) and rename it
`spanish-oral`. Files downloaded from the internet carry a quarantine flag, and macOS
(Gatekeeper) may then refuse to open `Spanish Practice.command` from an "unidentified
developer". Clear the flag once for the whole folder:

```bash
xattr -dr com.apple.quarantine ~/spanish-oral
```

Avoid folders that iCloud Drive syncs (Desktop and Documents, if "Desktop & Documents
Folders" is on). Your home folder is fine.

## Step 2: Run the setup

```bash
cd ~/spanish-oral
./setup_mac.sh
```

If Terminal says "permission denied", run `bash setup_mac.sh` instead.

The setup needs **uv**, a small tool that installs Python and the app's packages. If uv is not
installed yet, the setup asks "Install it now with the official installer from astral.sh?
[y/N]". Type `y` and press Return. The installer puts uv in `~/.local/bin`, and the setup
goes on by itself. (If you use Homebrew, you can instead run `brew install uv` first; then the
setup does not ask.)

The setup then:

- installs uv's own Python 3.12 (Homebrew's Python has no tkinter, which the window needs);
- creates `.venv` with the exact package versions in `requirements.lock`;
- downloads the two Kokoro voice model files (about 340 MB) into `models/` and checks them
  against their SHA-256 hashes;
- downloads the Whisper "small" speech model (about 470 MB) into `~/.cache/huggingface`.

When it is done, the last lines start with "Done. Double-click
'Spanish Practice.command' to start." Running the setup again is safe, and it is how you
update.

## Step 3: Open the app

There are two ways. Pick one.

**Double-click `Spanish Practice.command`** in Finder. A Terminal window opens, then the
practice window. Keep the Terminal window open while you practice. If macOS asks whether
**Terminal** may use the microphone (it may have asked already during the setup), click
**Allow**.

**Or make a Dock app** with `./make_mac_app.sh` (or `bash make_mac_app.sh` if Terminal says
"permission denied"). This needs the Xcode command line tools (`xcode-select --install`).
The script:

- builds `~/Applications/Spanish Practice.app`, which also shows in Launchpad and Spotlight;
- adds it to the Dock (the Dock restarts once);
- opens the window without a Terminal window. macOS asks for the microphone on behalf of
  **Spanish Practice** instead of Terminal.

While it runs, a second copy of the icon shows in the Dock's recent-apps area: that is the
practice window itself, so do not "Keep in Dock" that one. Run `./make_mac_app.sh` again if
you move the folder. The app's output goes to `~/Library/Logs/Spanish Practice.log`.

### Microphone permission

If you clicked Don't Allow, open System Settings > **Privacy & Security** > **Microphone** and
turn on **Terminal** (for `Spanish Practice.command`) or **Spanish Practice** (for the Dock
app). Then quit and reopen the app. The window tells you when macOS is blocking the
microphone.

Without a developer certificate, `make_mac_app.sh` signs the app "ad hoc". After you rebuild
it, macOS may see a new app and ask for the microphone again, or keep an old "off" setting.
If you have a code-signing certificate in your keychain, pass its name so the permission
survives rebuilds (`security find-identity -p codesigning` lists the names):

```bash
SPANISH_SIGNING_IDENTITY="Name of your certificate" ./make_mac_app.sh
```

To clear the app's microphone setting and be asked again:
`tccutil reset Microphone local.spanish-oral.practice`.

## Step 4: Practice

In the sidebar, under **You are**, choose **Trip (A)** or **Owen (B)**. Pick the script and a
level, and press **Start conversation**. Your partner's lines play through your headset.
When the dot turns red and it says "Your turn: speak now", say your line. The buttons, keys
and settings are described in [Using the window](../README.md#using-the-window).

## Updating

1. Quit Spanish Practice.
2. Get the new files: run `git pull` in the folder, or download the ZIP again, select
   everything inside the new folder, copy it, paste it into your `spanish-oral` folder and
   choose **Replace**. After a ZIP update, run the `xattr` command from step 1 again.
3. Run `./setup_mac.sh` again. The Dock app does not need to be rebuilt, unless you moved
   the folder.

Your practice history (`progress.db`) and settings (`gui_settings.json`) are not part of the
download, so they are kept. Do not delete the folder to update, or you lose your history.

## Troubleshooting

- **"This setup needs uv"**, and you answered N: run `./setup_mac.sh` again and type `y`, or
  install uv with Homebrew (`brew install uv`). **"uv is not at ... after installing"**: open
  a new Terminal window and run `./setup_mac.sh` again.
- **The setup stops while installing the packages**, with a message about "no wheels" or a
  "matching platform tag": this Mac runs macOS 13 or older (or it is an Intel Mac). Update to
  macOS 14 Sonoma or later (Apple menu > System Settings > General > Software Update), then
  run the setup again.
- **"Not set up yet. Run ./setup_mac.sh in this folder first."** when you open
  `Spanish Practice.command`: do step 2.
- **Nothing happens, or the window closes at once**: look at `gui.log` in the folder, the
  Terminal window (for `Spanish Practice.command`), or `~/Library/Logs/Spanish Practice.log`
  (for the Dock app).
- **The mic bar does not move**: pick your headset under **Microphone** in the sidebar, check
  the permission above, and check the input device in System Settings > Sound.
- **Starting is slow the first time**: the first time you practice a script, or use a new
  partner speed, the app makes your partner's voice clips while it says "Preparing voices…",
  then saves them in `cache/`, so the next time is quick. To make them all ahead of time
  (about 10 minutes): `.venv/bin/python study.py prepare all`.

## Uninstalling

1. Delete the `spanish-oral` folder. This also deletes your practice history.
2. If you made the Dock app: remove it from the Dock (right-click > Options > Remove from
   Dock), then delete `~/Applications/Spanish Practice.app` and
   `~/Library/Logs/Spanish Practice.log`.
3. Optional: delete the speech model in
   `~/.cache/huggingface/hub/models--Systran--faster-whisper-small`.
4. Optional: remove uv (`brew uninstall uv`, or the "Uninstallation" steps in
   [uv's documentation](https://docs.astral.sh/uv/getting-started/installation/#uninstallation)).
