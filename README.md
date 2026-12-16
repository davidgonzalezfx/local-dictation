# parakeet-dictation

A free, fully-local dictation popup for macOS — speak, and your words are typed
into whatever app has focus. Powered by NVIDIA's **open** Parakeet v3 weights
running on Apple Silicon via [MLX](https://github.com/ml-explore/mlx). No cloud,
no account, no word metering — nothing leaves your machine.

## Features

- **⌃Space** global hotkey — press to record, press again to transcribe & insert
- Live waveform popup with clickable **Transcribe** / **Cancel** buttons
- **Multilingual**: the model auto-detects the language per utterance (25
  European languages, incl. French, Spanish, German, Portuguese, …)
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

The model (`mlx-community/parakeet-tdt-0.6b-v3`, ~1.2 GB) is downloaded
automatically on first daemon start and cached by Hugging Face Hub.

## Setup

```bash
# 1. install the tools
brew install uv ffmpeg
brew install --cask hammerspoon

# 2. clone this repo and wire up Hammerspoon
git clone <this-repo> parakeet-dictation && cd parakeet-dictation
ln -s "$PWD/dictation.lua" ~/.hammerspoon/dictation.lua
echo 'require("dictation")' >> ~/.hammerspoon/init.lua   # if init.lua is new

# 3. start the daemon (background, logs to daemon.log)
./start.sh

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
pkill -f "own-dictation.py"    # daemon
# quit Hammerspoon from its menu bar icon, if desired
```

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
  launch; the download is ~1.2 GB once.

## Credits & licenses

- [senstella/parakeet-mlx](https://github.com/senstella/parakeet-mlx) — MLX
  implementation of NVIDIA Parakeet
- NVIDIA **parakeet-tdt-0.6b-v3** open weights (CC-BY-4.0) via
  [mlx-community](https://huggingface.co/mlx-community)
- [Hammerspoon](https://github.com/Hammerspoon/hammerspoon)

This project itself: see [LICENSE](LICENSE).
