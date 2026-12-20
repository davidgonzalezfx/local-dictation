# local-dictation

A free, fully-local dictation popup for macOS — speak, and your words are typed
into whatever app has focus. Speech is transcribed on-device by a warm model
daemon: NVIDIA's **open** Parakeet v3 weights on Apple Silicon via
[MLX](https://github.com/ml-explore/mlx) by default, with optional **Whisper**
and **Whistle** engines (see [Engine variants](#engine-variants)). No cloud,
no account, no word metering — nothing leaves your machine.

## Features

- **⌃Space** global hotkey — press to record, press again to transcribe & insert
- Live waveform popup with clickable **Transcribe** / **Cancel** buttons
- **Multilingual**: the model auto-detects the language per utterance (25
  European languages, incl. French, Spanish, German, Portuguese, …)
- Three swappable engines (**Parakeet** / **Whisper** / **Whistle**) behind one
  daemon script and the same HTTP API
- Result is **typed at the cursor** and **copied to the clipboard**
- Warm model daemon: first load takes a few seconds, then dictation latency is
  inference-only (~100–300 ms for a sentence)
- Esc cancels; runaway recordings auto-stop after 5 minutes

## Requirements

- Apple Silicon Mac (M1+)
- macOS with [Homebrew](https://brew.sh)
- [uv](https://docs.astral.sh/uv/) (`brew install uv`) — manages the Python env
- [Hammerspoon](https://www.hammerspoon.org/) (`brew install --cask hammerspoon`)
- [ffmpeg](https://ffmpeg.org) (`brew install ffmpeg`) — audio decoding for parakeet-mlx

The default model (`mlx-community/parakeet-tdt-0.6b-v3`, ~1.2 GB) is downloaded
automatically on first daemon start and cached by Hugging Face Hub. The Whisper
and Whistle engines download their own models the same way (see
[Engine variants](#engine-variants)).

## Setup

```bash
# 1. install the tools
brew install uv ffmpeg
brew install --cask hammerspoon

# 2. clone this repo and wire up Hammerspoon
git clone https://github.com/davidgonzalezfx/local-dictation && cd local-dictation
ln -s "$PWD/dictation.lua" ~/.hammerspoon/dictation.lua
echo 'require("dictation")' >> ~/.hammerspoon/init.lua   # if init.lua is new

# 3. start the daemon (background, logs to daemon.log)
./start.sh            # Parakeet engine (default)
# ./start.sh whisper  # or: Whisper engine
# ./start.sh whistle  # or: Whistle engine

# 4. reload Hammerspoon (menu bar icon → Reload Config) and grant permissions:
#    - Accessibility → Hammerspoon   (hotkey + typing into apps)
#    - Microphone    → your terminal (daemon audio capture)
```

## Usage

| Action | Input |
|---|---|
| Start recording | **⌃Space** (panel appears, waveform dances) |
| Stop & insert text | **⌃Space** again, or click **Transcribe** |
| Cancel | **esc** or click **Cancel** |

The popup shows a live waveform while recording and a "transcribing…" state
while the model works. Text is inserted into the focused app and placed on the
clipboard.

Stop everything:

```bash
pkill -f "dictation.py"    # daemon (any variant)
# quit Hammerspoon from its menu bar icon, if desired
```

## Engine variants

All three daemons serve the identical HTTP API on port 8737, so `dictation.lua`
works unchanged with any of them. Pick one when starting the daemon:

```bash
./start.sh [parakeet|whisper|whistle]   # default: parakeet
```

`start.sh` kills any running variant first — only one can run at a time, since
they all bind port 8737.

| | Parakeet (default) | Whisper | Whistle |
|---|---|---|---|
| Script | `own-dictation.py` | `whisper-dictation.py` | `whistle-dictation.py` |
| Start with | `./start.sh` | `./start.sh whisper` | `./start.sh whistle` |
| Engine | [MLX](https://github.com/ml-explore/mlx) | [MLX](https://github.com/ml-explore/mlx) (`mlx-whisper`) | [Cactus](https://github.com/cactus-compute/cactus) |
| Model | `mlx-community/parakeet-tdt-0.6b-v3` (~1.2 GB) | `mlx-community/whisper-large-v3-turbo-q4` | `cactus-compute/whistle` (~17 MB) |
| Languages | 25 European, auto-detected per utterance | ~100, auto-detected | en, fr, es, it, de, nl, pl |
| Extra deps | `ffmpeg` (brew) | none beyond `uv` | none beyond `uv` |

Notes:

- **Parakeet** — the tuned default: fast (~100–300 ms per sentence) and strong
  on European languages.
- **Whisper** (`whisper-large-v3-turbo`, 4-bit) — experimental alternative with
  the broadest language coverage, at the cost of a larger download.
- **Whistle** — experimental and tiny (~17 MB download). Runs on the Cactus
  engine rather than MLX, so it's the lightest option if you only need its
  seven languages.

Each engine's model is downloaded on that variant's first start and cached by
Hugging Face Hub; switching variants later just warm-loads from cache.

## How it works

```
┌─────────────────────────────┐        ┌──────────────────────────────┐
│ Hammerspoon (dictation.lua) │        │ own-dictation.py (uv-run Python)    │
│  ⌃Space hotkey              │ HTTP   │  mic capture (sounddevice)   │
│  popup canvas + waveform    │──────▶ │  Parakeet v3 via MLX (warm)  │
│  typing + clipboard         │◀────── │  tiny JSON API :8737         │
└─────────────────────────────┘        └──────────────────────────────┘
```

- **own-dictation.py** records 16 kHz mono, keeps a rolling level history for the
  waveform, and owns *all* MLX work in a single worker thread (MLX streams are
  thread-local — inference must not share threads with the load).
- **dictation.lua** draws the popup with `hs.canvas`, polls `GET /poll`, and
  inserts results via `hs.eventtap`. The waveform rendering is wrapped so it
  can never break the dictation flow.
- HTTP API: `GET /poll` · `POST /start` · `POST /stop` · `POST /cancel`

## Configuration knobs

- `dictation.lua` top: `PANEL_W`/`PANEL_H`, `N_BARS`, wave gain (`* 70`),
  attack/decay (`0.6` / `0.85`), hotkey binding
- `own-dictation.py` top: `MODEL_ID`, `SAMPLE_RATE`, `PORT`, `MAX_RECORDING_SECS`

## Troubleshooting

- **"Address already in use"** — an old daemon is still running: `./start.sh`
  now kills it first, or `pkill -f own-dictation.py` manually.
- **"Could not start (daemon busy…)"** — the Lua clears stale sessions and
  retries once; if it still fails, check `daemon.log`.
- **Silent waveform / no transcription** — check the Microphone permission for
  the app running the daemon (e.g. your terminal).
- **"model still loading"** right after start — wait a few seconds on first
  launch; the model downloads once per engine (~1.2 GB for Parakeet, ~17 MB for
  Whistle).

## Credits & licenses

- [senstella/parakeet-mlx](https://github.com/senstella/parakeet-mlx) — MLX
  implementation of NVIDIA Parakeet
- NVIDIA **parakeet-tdt-0.6b-v3** open weights (CC-BY-4.0) via
  [mlx-community](https://huggingface.co/mlx-community)
- [Hammerspoon](https://github.com/Hammerspoon/hammerspoon)

This project itself: see [LICENSE](LICENSE).
