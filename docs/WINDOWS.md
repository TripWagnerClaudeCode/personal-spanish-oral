# Spanish Practice on Windows

## The easiest way: open it in your browser

1. Open **[https://tripwagnerclaudecode.github.io/personal-spanish-oral/](https://tripwagnerclaudecode.github.io/personal-spanish-oral/)** in **Microsoft Edge** or **Google Chrome**.
2. The first time, the page downloads the speech-recognition model once. Wait for the
   progress bar to finish. Next time it opens right away from your browser's storage.
3. When the browser asks to use your microphone, click **Allow**.
4. Under **You are**, choose **Owen (B)**, pick the script, and press **Start conversation**.

Nothing is installed, so Windows Smart App Control has nothing to block. Speech
recognition runs inside your browser: your voice never leaves your computer. Your
progress is saved in that browser on that computer. Script changes appear on the page
automatically a few minutes after they are pushed to GitHub.

Use a headset with a microphone. With speakers, the microphone hears your partner's voice.

## The installer (if Smart App Control is off)

1. Download **[SpanishPracticeSetup.exe](https://github.com/TripWagnerClaudeCode/personal-spanish-oral/releases/latest/download/SpanishPracticeSetup.exe)** (about 1 GB). It is also on this
   project's **Releases** page on GitHub.
2. Double-click it in your Downloads folder.
3. If Windows says **"Windows protected your PC"**, click **More info**, then **Run anyway**.
   Windows shows this for any downloaded program that is not signed with a paid
   certificate. This is a small student project without one.
4. Click **Install**. It takes a minute or two and needs no administrator password.
   Spanish Practice opens when it is done, and it gets a **Spanish Practice** icon on your
   Desktop and in the Start Menu.
5. In the sidebar, under **You are**, choose **Owen (B)**. Pick the script and press
   **Start conversation**. The first time, the app prepares your partner's voice for a
   minute before it starts. If Windows asks whether Spanish Practice may use your
   microphone, click **Yes**. If the microphone stays silent, see
   [Step 3: Allow the microphone](#step-3-allow-the-microphone).

**Script changes come by themselves.** Each time the app opens with internet, it gets the
newest version of the scripts from GitHub. Offline it uses the last copy it has. You only
need to download the installer again if you are told there is a new version of the app;
running it again keeps your progress and settings (they are saved in
`%LOCALAPPDATA%\Spanish Practice`).

To uninstall: Settings > Apps > Installed apps > **Spanish Practice** > Uninstall.

The installer needs a 64-bit Windows 10 or 11 PC and about 2 GB of free space. A headset
with a microphone is strongly recommended (see [What you need](#what-you-need)).

## The other way: install from the source files

Use this if the installer does not work on your PC, or if you want to change the code.
It installs the same app from this folder. It takes about 15 to 30 minutes, most of it
waiting for downloads. You do not need to know any programming.

## What you need

- **A 64-bit Windows 10 or 11 PC.** To check: Settings > System > About. "System type"
  should say "64-bit operating system, x64-based processor".
  - If it says "ARM-based processor" (for example a laptop with a Snapdragon chip), you need
    Windows 11. The setup then installs the regular (x64) Python, which Windows 11 runs
    through its built-in emulation. This should work, a little slower, but it has not been
    tested on an ARM PC yet. Windows 10 on ARM does not work.
  - It does not work in Windows "S mode".
- **About 3 GB of free disk space.**
- **Internet, only for the setup.** After that the app works offline. Your voice and your
  scores never leave your PC.
- **A headset with a microphone (strongly recommended).** With speakers, the microphone hears
  your partner's voice and can mistake it for you.

## Step 1: Get the files

The simplest way is to download a ZIP file.

Tip: this guide gives file names with their endings, like `setup_windows.cmd`. Windows hides
these endings unless you turn them on. To see them: in File Explorer, on Windows 11 click
**View** > **Show** > **File name extensions**; on Windows 10 open the **View** tab and tick
**File name extensions**.

1. On this project's GitHub page, click the green **Code** button, then **Download ZIP**.
   A file with a name like `personal-spanish-oral-main.zip` lands in your Downloads folder.
2. Recommended: right-click the ZIP file and choose **Properties**. If there is an
   **Unblock** check box near the bottom, tick it and click **OK**. This tells Windows you
   trust this download, so it asks fewer questions later.
3. Right-click the ZIP file, choose **Extract All...**, then click **Extract**.
4. In the folder that opens, open folders until you see files named `setup_windows.cmd`,
   `gui.py` and `README.md`. There is usually a folder inside a folder with the same name.
   The folder that holds those files is the app folder.
5. Move the app folder to your user folder and give it a short name:
   1. Go up one level (press **Alt+Up arrow**), so that you see the app folder itself.
      Click it once and press **Ctrl+X** (cut).
   2. Click the address bar at the top of File Explorer, type `%USERPROFILE%` and press
      **Enter**. This opens your user folder, `C:\Users\<your name>`.
   3. Press **Ctrl+V** (paste).
   4. Click the folder once, press **F2**, type `spanish-oral` and press **Enter**.

You should now have `C:\Users\<your name>\spanish-oral\setup_windows.cmd`.

Keep this short path. The setup creates files deep inside the folder, and Windows has trouble
with file paths longer than 260 characters. So do not run the setup from the extracted folder
in Downloads, or from any other deep folder.

Do not put the folder inside OneDrive. On many PCs the Desktop and Documents folders are in
OneDrive, which syncs files and can move them off the PC while setup is using them. Your
user folder itself is not synced, so it is a safe place.

**Other way, if you use Git:** Git is a tool programmers use to download and update code.
With it, updating later is one command. Install Git for Windows from
<https://git-scm.com> if you do not have it. On GitHub, click **Code** and copy the HTTPS
address. Then open Command Prompt (Start menu, type `cmd`, press Enter) and run:

```
cd %USERPROFILE%
git clone <the address you copied> spanish-oral
```

## Step 2: Run the setup

1. Open your `spanish-oral` folder and double-click **`setup_windows.cmd`**. If file
   extensions are hidden, it shows as `setup_windows` with the type "Windows Command Script".
   (Do not use `setup_windows.ps1`: double-clicking that one just opens it as text.)
2. Windows may warn you before it runs:
   - A blue box, **"Windows protected your PC"**: click **More info**, then **Run anyway**.
   - **"Open File - Security Warning"** or "The publisher could not be verified": click
     **Run**.

   If you ticked **Unblock** in Step 1, you probably will not see either. Windows shows
   these warnings for any script downloaded from the internet that is not signed with a
   paid code-signing certificate. This is a small student project without one.
   The setup is plain text: you can open `setup_windows.ps1` in Notepad and read what it
   does.
3. A black window opens and shows progress. Leave it open. It goes through 6 steps, from
   "Step 1 of 6" to "Step 6 of 6":
   1. checks this PC. On an ARM PC it says so here, and if the folder is inside OneDrive it
      warns you (see Step 1 above).
   2. installs **uv**, a small tool that installs Python and the app's packages. It goes into
      your own user account. The uv installer may tell you to restart your shell or to add a
      folder to your PATH: ignore that, the setup finds uv by itself.
   3. installs **Python 3.12** just for this app (it does not change any other Python on your
      PC), and the app's packages into a `.venv` folder inside `spanish-oral`.
   4. downloads the **voice model** (about 340 MB) into the `models` folder.
   5. downloads the **speech-recognition model** (about 470 MB). This is what listens to you.
   6. creates a **Spanish Practice** shortcut on your Desktop and in the Start Menu.

   This takes about 5 to 20 minutes, depending on your internet connection. During the big
   downloads the window may show no new lines for several minutes. That is normal: wait.
4. Windows may ask you two things while it runs:
   - **Only on PCs that do not have it yet:** during "Step 3 of 6", the setup installs the
     **Microsoft Visual C++ Redistributable**, a free Microsoft component that many programs
     use. Windows asks **"Do you want to allow this app to make changes to your device?"**
     (Verified publisher: Microsoft Corporation). Click **Yes**. A small Microsoft installer
     window shows a progress bar and closes by itself. If your Windows account is not an
     administrator, Windows asks for an administrator's password instead. If you click
     **No**, the setup stops: run it again and click **Yes**.
   - The first time you start a conversation, Windows may ask whether Python may use your
     microphone. Click **Yes** (or **Allow**).
5. When it is done, it says **Done. Spanish Practice is installed.** in green, followed by
   "Press any key to continue". Press any key to close the window.
   - If it says **Setup stopped:** in red, the rest of that line says why. Go to
     [Troubleshooting](#troubleshooting).
   - If it says **Setup finished, but with problems:** in yellow, the app is installed, but
     a part did not work (the lines under it say which). The window then says "The app may
     still work: try it." Run `setup_windows.cmd` again; it only downloads what is missing.

## Step 3: Allow the microphone

Windows has privacy switches that can block the microphone for every app.

- **Windows 11:** open Settings > **Privacy & security** > **Microphone**. Turn on
  **Microphone access**, and further down, **Let desktop apps access your microphone**.
- **Windows 10:** open Settings > **Privacy** > **Microphone**. Turn on **Allow apps to
  access your microphone** and **Allow desktop apps to access your microphone**. If it says
  microphone access for this device is off, click **Change** and turn it on.

Quick way to this page: press **Windows+R**, type `ms-settings:privacy-microphone` and press
**Enter**.

Plug in your headset before you open the app. The app lists the microphones it finds when it
opens, so if you plug the headset in later, close the app and open it again.

## Step 4: Open the app

Double-click **Spanish Practice** on your Desktop, or open the Start Menu and type
"Spanish". The window, titled "Spanish Oral Practice", opens after a few seconds.

## Step 5: Your first session

1. In the sidebar on the left, under **You are**, click **Owen (B)**.
2. Under **Script**, pick **Las vacaciones** or **De compras**.
3. Under **Level**, choose how much help you want:
   - **Read-along**: your whole line is on screen. A good place to start.
   - **Cue**: only your first few words.
   - **Blank**: nothing on screen.
   - **Exam run**: like the real exam. No hints, scores only at the end, and your partner
     sometimes says his line a little differently.
4. Scroll down the sidebar to **Microphone** and pick your headset (or leave
   "Default microphone" if your headset is the default). The sidebar scrolls with the
   mouse wheel.
5. Scroll back up and press **Start conversation** at the top of the sidebar. It says
   "Loading speech models…" and then "Preparing voices…". The first time you practice a
   script (or at a new partner speed), this takes longer, because the app makes your
   partner's voice clips. After that they are saved, and it starts in a few seconds.
6. Trip's lines play through your headset. When the dot turns red and it says
   **"Your turn: speak now"**, say your line. When you stop talking, it says "Checking…"
   for a moment, and then Trip answers you, like the real exam. The **mic** bar at the top
   right moves when the microphone hears you.
7. Your score appears on each of your lines:
   - green: right
   - orange: an accent or spelling difference that is forgiven
   - red: a missing word `[word]`, or a wrong word crossed out with what it heard after the arrow
   - purple: an extra word `+word`
8. Press **Stop** (or Esc) at any time. When the run ends, the **Review** tab opens with
   your score for every line you said. The **Progress** tab shows your history.

The app remembers your settings, so next time **Owen (B)** is already selected.

## Buttons and keys

Every control is a button at the bottom of the window, and most have a key. The keys work
while a conversation is running.

| Button | Key | What it does |
|---|---|---|
| Back | Left arrow | go back one exchange: partner's line again, then your previous line |
| Retry my line | R | say your current (or just-finished) line again |
| Otra vez | O, or say "otra vez" | your partner repeats his line |
| Skip line | S | skip your line (counts as 0%) |
| Continue | Enter or Right arrow | partner talking: jump to your turn. You talking: done, check me now. Paused: go on |
| Hint | H | show more of your line (each press shows three more words) |
| Hear my line | L | hear your line read correctly |
| Pause / Resume | Space | |
| Stop | Esc | end the run and open the review |
| Start over | (none) | back to the top of the script |

Other useful buttons in the sidebar:

- **Weak lines**: practice up to 8 of your weakest lines, each after your partner's line
  before it.
- **Recovery drill**: your partner says his line a different way, you answer in your own
  words, then you both go back to the script.
- **Lines from / to**: practice only part of the script. Leave both empty for the whole
  script.

## English translation and partner speed

- **Show the English once a line is said** (on by default, under "During the
  conversation"): after a line has been said, its English translation appears under it in
  small grey text. A "≈" in front means your partner reworded his line, so the English is
  only approximate.
- **Partner's voice**: a slider from 0.60x to 1.20x. Slower is easier to follow. You can
  change it during a conversation; it applies from his next line. The first time you use a
  new speed, each line takes a few seconds to prepare.

## Updating to a newer version

1. Close Spanish Practice. If it is still open when you run the setup, the setup stops with
   "Spanish Practice is open. Close its window, then run setup again."
2. Get the new files:
   - **ZIP:** download the ZIP again, unblock it and extract it as in Step 1. Open folders
     until you see `setup_windows.cmd`. Press **Ctrl+A** (select all) and **Ctrl+C** (copy).
     Open your `spanish-oral` folder, press **Ctrl+V** (paste), and choose
     **Replace the files in the destination**.
   - **Git:** in Command Prompt, run `cd %USERPROFILE%\spanish-oral` and then `git pull`.
3. Double-click `setup_windows.cmd` again. It is quicker the second time, because it only
   downloads what is missing or changed.

Your practice history (`progress.db`) and your settings (`gui_settings.json`) are kept. They
are not part of the download, so copying the new files over the old ones does not touch
them. Do not delete the folder to update, or you lose your history.

## Troubleshooting

**The mic bar does not move, or your turn never ends.**

- Press Stop. In the sidebar under **Microphone**, pick your headset. Then start again. If
  your headset is not in the list, close the app, check that the headset is plugged in, and
  open the app again.
- Check that the headset is plugged in and its mute switch is off.
- Check the privacy switches in [Step 3](#step-3-allow-the-microphone).
- In Windows Settings > System > Sound, under **Input**, choose your headset and speak. If
  the bar there does not move either, the problem is the headset or Windows, not the app.

The app also tells you what went wrong in a message box:

- "Windows is not letting Spanish Practice use the microphone": turn on the privacy
  switches in Step 3, check that the headset is plugged in and not muted, then close and
  reopen Spanish Practice.
- "Microphone or headset not available" or "The microphone stopped sending audio": plug the
  headset in (or back in), pick it again under **Microphone**, and start again.
- "Your partner's voice files are missing" or "The speech model is downloaded once, the
  first time": connect to the internet and run `setup_windows.cmd` again.
- "A Windows component the speech models need is missing": the Microsoft Visual C++
  Redistributable is not installed. Run `setup_windows.cmd` again; it installs it (click
  **Yes** when Windows asks). Or install it yourself from the link in the message.
- "Something went wrong" or "Spanish Practice could not start": the details are in
  `gui.log` (see "The app does not open" below).

**The app scores words you did not say, or answers itself.** The microphone is hearing your
partner through the speakers. Use a headset.

**The setup failed.** Read the line that starts with "Setup stopped" in the black window.
Most failures (a dropped internet connection, a busy download server) go away if you run
`setup_windows.cmd` again. It is safe to run as many times as you like. If the message
mentions a path that is too long, move the folder as in [Step 1](#step-1-get-the-files) and
run the setup there. If it fails at the same place every time, send a screenshot of the
window to Trip.

**The black window says "running scripts is disabled on this system", "is not digitally
signed" or "blocked by group policy".** This happens on some school or work PCs: the
organization blocks PowerShell scripts with Group Policy, and the setup cannot get around
that. If you did not tick **Unblock** in Step 1, download the ZIP again, unblock it, extract
it and try once more; on some PCs that is enough. Otherwise use your own PC, or ask the PC's
IT department.

**Your antivirus blocked something.** Some antivirus programs stop newly downloaded tools
(such as `uv.exe`) or quarantine files while setup runs. Signs are messages like
"Access is denied" or a file that is "not found". Open your antivirus, look at its
quarantine or history, restore the file, and allow the `spanish-oral` folder. In Windows
Security this is under Virus & threat protection > Protection history. Then run the setup
again. If Windows says **Smart App Control** blocked something, send a screenshot to Trip.

**The app does not open.**

- Open `gui.log` in your `spanish-oral` folder with Notepad. The last lines say what went
  wrong.
- To see the error directly: open your `spanish-oral` folder in File Explorer, click the
  address bar, type `cmd` and press Enter. A Command Prompt opens in that folder. Run
  `.venv\Scripts\python.exe gui.py`.
- Running `setup_windows.cmd` again fixes most broken installs. It also puts back a missing
  shortcut.

**Starting is slow the first time.** The first time you practice a script, or use a new
partner speed, the app makes your partner's voice clips while it says "Preparing voices…",
then saves them in the `cache` folder, so the next time is quick. Starting a conversation
also loads the speech model, which takes a few seconds. To make all the clips at
once ahead of time (about 10 minutes): open a Command Prompt in your `spanish-oral` folder as
described above, and run `.venv\Scripts\python.exe study.py prepare all`.

## Uninstalling

1. Delete your `spanish-oral` folder. This also deletes your practice history.
2. Delete the **Spanish Practice** shortcut on your Desktop. For the Start Menu one, find it
   in the Start Menu, right-click it, choose **Open file location** (on Windows 11 it may be
   under **More**), and delete it there.
3. Optional: delete the speech-recognition model. In File Explorer's address bar, type
   `%USERPROFILE%\.cache\huggingface\hub` and press Enter, then delete the folder
   `models--Systran--faster-whisper-small`. If no other program on your PC uses Hugging Face
   models, you can delete the whole `%USERPROFILE%\.cache\huggingface` folder instead.
4. Optional: remove uv and the Python it installed. Follow the "Uninstallation" steps in
   uv's documentation: <https://docs.astral.sh/uv/getting-started/installation/#uninstallation>.
   Only do this if nothing else on your PC uses uv.

If the setup installed the Microsoft Visual C++ Redistributable, leave it: many other programs
use it too.
