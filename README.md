# Spanish oral practice partner (SPAN 1100)

A practice partner for our SPAN 1100 oral exam. You choose your role, the app speaks your
partner's lines out loud (Kokoro text-to-speech), and you say your own lines into the
microphone. Each of your lines is transcribed on your computer (faster-whisper), compared
word by word with the script, scored, and saved, so you can see your progress and drill the
lines you keep missing. The two dialogues in `scripts/` ("Las vacaciones" and "De compras")
are the ones we wrote for the exam: Trip is A and Owen is B. After the one-time setup it runs
offline: it loads both models from disk and does not go online. (Only if the Whisper model is
missing, for example because its download failed during setup, does the app download it from
Hugging Face the next time you practice.) Your voice and your scores never leave your
computer.

## Install

- **Any computer, nothing to install:** open **[the web version](https://tripwagnerclaudecode.github.io/personal-spanish-oral/)** in Edge or Chrome. Speech recognition (Whisper) runs inside the browser, so your voice stays on your computer. Source: [web/](web/). It is rebuilt and published by `.github/workflows/pages.yml` whenever the scripts change.
- **Windows 10 or 11, installer (blocked if Smart App Control is on):** download and run
  **[SpanishPracticeSetup.exe](https://github.com/TripWagnerClaudeCode/personal-spanish-oral/releases/latest/download/SpanishPracticeSetup.exe)** (about 1 GB, from the Releases page). It has
  everything inside, needs no administrator rights, and gets script updates from this repo
  each time it opens. Guide: [docs/WINDOWS.md](docs/WINDOWS.md).
- **Windows 10 or 11, from the source files:** put this folder at a short path outside OneDrive (for example
  `C:\Users\<you>\spanish-oral`), then double-click `setup_windows.cmd` in it.
  Step-by-step guide: [docs/WINDOWS.md](docs/WINDOWS.md).
- **Mac (Apple Silicon, macOS 14 or later):** run `./setup_mac.sh` in Terminal (it offers to
  install [uv](https://docs.astral.sh/uv/) if you do not have it; Homebrew is optional), then
  double-click `Spanish Practice.command` (or run `./make_mac_app.sh` for a Dock icon).
  Step-by-step guide: [docs/MAC.md](docs/MAC.md).

Running the setup again is safe. It is also how you update after getting a newer copy.

### System requirements

| | Windows | Mac |
|---|---|---|
| Computer | 64-bit Windows 10 or 11 on an Intel or AMD processor, not in S mode. Windows 11 on ARM should work through x64 emulation (setup installs x64 Python there) but has not been tested on ARM hardware; Windows 10 on ARM does not work. | Apple Silicon (M1 or later) with macOS 14 Sonoma or later |
| Disk space | about 3 GB free | about 3 GB free |
| Internet | only during setup | only during setup |
| Audio | a headset with a microphone, strongly recommended | same |

A headset matters: with speakers, the microphone hears your partner's voice and can take it
for your answer.

Setup puts Python 3.12 and the exact package versions in `requirements.lock` into `.venv`,
the Kokoro voice model (about 340 MB) into `models/`, and the Whisper "small" speech model
(about 470 MB) into the Hugging Face cache in your home folder. On a Windows PC that lacks
it, setup also installs the Microsoft Visual C++ Redistributable (Windows asks for permission
once). The repository itself contains no model files.

## Using the window

Open **Spanish Practice**: on Windows, the Desktop or Start Menu shortcut; on a Mac,
`Spanish Practice.command` or the Dock app.

1. In the sidebar, under **You are**, choose **Trip (A)** or **Owen (B)**.
2. Pick the **Script** and a **Level**.
3. Press **Start conversation** and say the whole script. When you stop speaking, the app
   checks your line for a moment ("Checking…"), the score appears on the line, and your
   partner answers, like the real exam. Nothing stops you unless you ask it to.

The top of the window shows what is happening ("Your turn: speak now" with a red dot when it
is listening) and a **mic** level bar that moves when the microphone hears you.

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

The keys work while a conversation is running, except while you are typing in a box in the
sidebar.

### Sidebar

| Setting | What it does |
|---|---|
| Weak lines | up to 8 of your weakest lines (lowest scores, due for review), each after the partner line before it. Uses spaced repetition. |
| Recovery drill | your partner says his line a different way, you answer in your own words, then you both go back to the script |
| Script | which dialogue |
| You are | Trip (A) or Owen (B) |
| Partner's voice | speed from 0.60x to 1.20x. Slower is easier to follow. A change applies from his next line, even mid-conversation. A new speed takes a few seconds per line the first time. |
| Level | **Read-along**: your whole line on screen. **Cue**: only your first words. **Blank**: nothing on screen. **Exam run**: no hints, scores only at the end, and your partner may reword some of his lines (a slider sets how often; default 20%). |
| Pronunciation | how forgiving the scoring is about how a word sounded: **Strict** (only accents and spelling forgiven), **Balanced** (also one sound off), **Memorization** (default: any word that sounds close). Missing, extra or different words always count. |
| Timing | how long you may pause mid-line before your turn ends (Auto = 1.5 to 3 s by line length, or 1 to 6 s), and how many seconds of silence before a hint appears (2 to 15 s, default 4, or never). Automatic hints appear at the Cue and Blank levels. |
| During the conversation | score each line as you go, or only at the end; stop me when I make a mistake; show my partner's lines; show the English once a line is said |
| Lines (from / to) | practice part of the script; leave empty for the whole script |
| Microphone | which microphone to use (saved by name, so it survives unplugging) |

With "Show the English once a line is said" on, the English translation appears in small
grey text under each line after it has been said. A "≈" in front means your partner reworded
his line, so the English is approximate.

### Tabs

- **Conversation**: the script, your scores, and the controls.
- **Review** (opens at the end): first-try and final score for each line, every try word by
  word, and buttons to practice the selected lines, everything you missed, or the whole
  script again.
- **Progress**: every line's history (tries, average, last score, hints, pause before
  speaking, words per minute) and when it is next due for review.

### Files the app writes

These stay on your computer and are not part of the repository:

| File | What it holds |
|---|---|
| `progress.db` | your practice history and review schedule |
| `gui_settings.json` | the window's settings |
| `cache/` | your partner's voice clips, made the first time each line is spoken |
| `gui.log` | errors, if any |

On a Mac, the Dock app also writes `~/Library/Logs/Spanish Practice.log`.

## Command-line tool

`study.py` is the older, line-by-line version of the practice partner. It runs in a
terminal and shares `progress.db` with the window. Run it from this folder with the
virtual environment's Python (`.venv`). Plain `python` on its own is usually a different
Python without the packages, so it fails.

| | Activate once per terminal window | Or type the full path each time |
|---|---|---|
| Windows (Command Prompt) | `.venv\Scripts\activate` | `.venv\Scripts\python.exe study.py ...` |
| Mac (Terminal) | `source .venv/bin/activate` | `.venv/bin/python study.py ...` |

After activating, `python` means the venv's Python, so the commands below work as written.
On Windows, `practice.cmd` also runs `study.py` with the venv's Python (`practice.cmd weak`);
double-clicked, it starts `play vacaciones --level cue`.

```
python study.py play vacaciones                    # you are A, level cue
python study.py play compras --role B --level blank
python study.py play vacaciones --from 13          # start at turn 13 (if it is yours, the partner line before it comes first)
python study.py play vacaciones --loop 9-13        # repeat turns 9 to 13 until you press q
python study.py play vacaciones --level exam       # the partner rewords about 20% of his lines
python study.py play vacaciones --level exam --deviate 0.5 --seed 7
python study.py drill compras                      # recovery drill: the partner goes off-script
python study.py weak                               # drill your weakest lines (both roles)
python study.py stats                              # per-line progress table
python study.py devices                            # list audio devices
python study.py prepare all                        # make every voice clip ahead of time (about 10 minutes)
```

`<script>` takes a slug or a short name: `vacaciones`, `compras`.

Other options: `--no-audio` (text only), `--model small` (Whisper size), `--db FILE` (or the
environment variable `STUDY_DB`), `--no-color`, `--device N` or `--device IN,OUT` (pick the
microphone and headphones by the numbers `devices` prints), `--pause SEC` (how much silence
ends your line; by default 1.5 s, a little longer for long lines, up to 3 s), `--hint-after SEC`
(0 = never; default 4), and `--leniency strict|balanced|memorization` (default `strict`;
the window defaults to Memorization).

### Levels

| Level | What you see for your line | Hint after 4 s of silence |
|---|---|---|
| `readalong` | the whole line | none needed |
| `cue` | the first 3 words and "…" | the first 6 words |
| `blank` | "(your line)" | the first 3 words, shown and spoken |
| `exam` | "(your line)" | none, and no retry prompts. The partner may reword his lines (`--deviate`). You are still scored strictly against the script. A scorecard prints at the end. |

The partner's lines are always shown on screen and spoken.

### Keys and voice command

- After a line that is not perfect (all levels except exam): `r` retry, `h` hear the line
  (spoken in a second voice and shown), `c` or Enter continue, `q` quit.
- Say **"otra vez"** (or "otra vez, por favor") instead of your line, and the partner repeats
  what he just said. It is never scored.
- Ctrl+C stops at any point and still prints the scorecard so far.

### Drill and weak

- **drill**: for each partner line followed by one of yours, the partner says a reworded
  version from `variants.json`. You answer freely. The tool shows what you said, your scripted
  line, and which key words you covered (`covered 2/3: ✓bonito ✓montañas ✗lago grande`). Then
  it goes back to the script: the partner says his real line and you say yours, scored
  strictly. Options: `--from N` and `--n K`.
- **weak**: picks the lines that are due for review, that you have never said perfectly, or
  whose last try was not a clean first-try perfect (a slip, a hint, or a fix on retry), worst
  first. It covers both roles unless you pass `--role`. For each one, the partner gives the
  line before it as context and you say yours, up to 3 tries. Spaced repetition (SM-2) is
  graded on your first try.

## How scoring works

- Comparison is word by word, ignoring case and punctuation. Numbers Whisper writes as digits
  ("4") count as words ("cuatro").
- Hard errors count against your score: **missing** `[word]`, **wrong** `~~word~~ → heard`,
  **extra** `+word`. Accuracy = (words − errors) / words.
- Differences in **accent or spelling only** are shown in orange and are **not counted**. For
  example `que` vs `qué` (Whisper often drops accents), or sound-alike spellings like `Mayne`
  vs `Maine`. Whisper is primed with the names in the scripts (Owen, Trip, Maine, Vermont,
  Francia) so they come out right. When Whisper splits or joins words (`adónde` heard as
  `a dónde`, `qué tal` as `kital`), that is also a soft spelling difference.
- The Pronunciation setting decides how far a word may sound off and still be forgiven. Short
  words of one or two sounds (a, y, el, la, hoy) are never forgiven: mixing those up is a
  memory slip, not an accent.
- Word order counts: a word said in the wrong place scores as missing where it belongs and
  extra where it was said.
- The first try is kept separately from retries, so you can see what you recalled cold.
- Each attempt is stored in `progress.db` with its accuracy, whether you used a hint, your
  hesitation (the time before you started speaking) and your words per minute. Recordings are
  not saved; only the text Whisper heard is.

## variants.json

`variants.json` holds the partner's (and your) alternate wordings, used by the exam level and
the recovery drill: `{ "<script slug>": { "<turn n>": { "variants": [...], "keywords": [...] } } }`.
Each turn has 3 to 4 rewordings. `keywords` are the content words a free answer should cover.
After editing it (keep it valid JSON), run `python study.py prepare all` to voice the new
lines. `tests/test_variants.py` checks that it still covers every turn.

## What is in this folder

| Path | What it is |
|---|---|
| `gui.py` | the window |
| `conversation.py` | the conversation engine the window runs |
| `study.py` | the command-line tool, and shared script helpers |
| `audio.py`, `asr.py`, `align.py`, `db.py` | voice and microphone, speech recognition, scoring, progress database |
| `scripts/`, `variants.json` | the two dialogues and their alternate wordings |
| `parse_scripts.py` | turned our course PDF into `scripts/*.json` (the PDF is not included) |
| `roundtrip_test.py` | an early check: Kokoro says a few lines and Whisper transcribes them back |
| `setup_windows.cmd`, `setup_windows.ps1` | Windows setup |
| `practice.cmd` | Windows: runs `study.py` with the venv's Python |
| `setup_mac.sh`, `Spanish Practice.command`, `make_mac_app.sh` | Mac setup and launchers |
| `requirements.lock` | exact package versions |
| `assets/` | the app icon (`icon.png`, and `icon.ico` for Windows) |
| `docs/` | the step-by-step install guides for Windows and Mac |
| `tests/` | unit tests and an end-to-end simulation |
| `latest_scripts.py` | the installed Windows app downloads the newest scripts from GitHub at start |
| `installer/SpanishPractice.iss`, `.github/workflows/windows-installer.yml` | build and publish `SpanishPracticeSetup.exe` (Actions > windows installer > Run workflow) |
| `.github/workflows/tests.yml` | GitHub Actions: a fresh install and a window check on Windows and macOS |

## Testing

Run these from this folder with the venv's Python (see the table above):

- `python -m unittest discover -s tests` runs the unit tests (setup skips them unless you run it
  with `-RunTests` on Windows or `RUN_TESTS=1` on a Mac). One test
  opens the microphone for a moment and is skipped if there is none.
- `python tests/sim_session.py` runs an end-to-end session of the command-line tool with a
  **simulated mic**. "You" are faked with a third Kokoro voice making deliberate mistakes. It
  covers play, exam, drill, weak and stats, and it never plays sound. `--sim PLAN.json` drives
  any command the same way:
  `{"listens": [[["silence", 5], ["text", "..."]], ...], "keys": ["r", "c"], "loops": 1}`.
- `python gui.py --sim PLAN.json --db temp.db --autostart` opens the window with a simulated
  mic.

The real microphone path has been used with a live voice on a Windows PC and on a Mac.

## Credits and licenses

This project's code is under the MIT License: see [LICENSE](LICENSE). Setup downloads
third-party software and models that keep their own licenses, including Kokoro-82M
(Apache-2.0), Whisper small (MIT) and eSpeak NG (GPL-3.0-or-later). The full list is in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
