# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local macOS dictation tool: ⌃Space records from the mic, Parakeet v3 (MLX, Apple Silicon) transcribes, and the text is typed into the focused app and copied to the clipboard. There are only three source files: `own-dictation.py` (daemon), `dictation.lua` (Hammerspoon client), and `start.sh` (restarts the daemon).

## Commands

There is no build step, package manifest, test suite, or linter configured. Verification is manual: run the daemon and dictate.

- Start/restart the daemon (kills any running instance, runs in background, appends to `daemon.log`): `./start.sh`
- Run the daemon in the foreground for debugging: `uv run own-dictation.py`. Dependencies come from the PEP 723 header at the top of the file; `uv` resolves them, so there is no requirements file or venv to manage by hand.
- Stop the daemon: `pkill -f own-dictation.py`
- Check daemon state by hand: `curl -s http://127.0.0.1:8737/poll`
- Apply Lua changes: symlink `~/.hammerspoon/dictation.lua` points at this repo, so reload Hammerspoon (menu bar → Reload Config). Python changes need `./start.sh` (model reload takes ~5–15s).
- Logs: `daemon.log` (gitignored). Hammerspoon console for Lua errors.

## Architecture

Two processes communicate over a localhost HTTP API on port 8737. Neither side can work alone: the daemon holds the model and mic, Hammerspoon owns the hotkey, popup, and text insertion.

**Daemon (`own-dictation.py`)**
- A single state machine in the `state` dict: `idle → recording → transcribing → idle`. All transitions happen under `lock`.
- Audio: `sounddevice` input stream at 16 kHz mono int16. The callback appends blocks only while `phase == "recording"` and maintains a 64-sample level history that the popup draws as its waveform.
- Transcription: `stop()` concatenates the blocks into a temp WAV and puts its path on the `jobs` queue. The `worker()` thread is the only place MLX runs. MLX streams are thread-local, so model load and inference must stay on that one thread; don't call MLX from the HTTP handlers.
- A `threading.Timer` (`MAX_RECORDING_SECS`) auto-stops runaway recordings. `start()`, `stop()` and `cancel()` each cancel it, so there is at most one live timer.
- `start()` while already recording silently cancels the stale session and starts fresh. `start()` during `transcribing` is refused.

**Client (`dictation.lua`)**
- `⌃Space` toggles: if the panel is showing it calls `stopDictation`, otherwise `startDictation`. Esc and the Cancel button call `/cancel`.
- `startDictation` calls `POST /start`. On failure it posts `/cancel` and retries once, which clears a stale daemon session. Only after the panel appears does it arm the 50 ms `poll` timer.
- `poll` calls `GET /poll`, redraws the waveform (wrapped in `pcall`; on error it sets `wavesOK = false` and stops drawing, but dictation keeps working), and when `phase == "idle"` it either shows an error alert or types the text.
- Typing: `insertText` splits on newlines and sends each line with `hs.eventtap.keyStrokes`, spaced 20 ms apart, so long text doesn't drop characters.
- Output muting: `muteOutput` mutes the default output device when recording starts, and remembers which device it muted. `restoreOutput` unmutes that exact device. It runs on stop, on hide, and on Hammerspoon shutdown. The daemon has no knowledge of this; mute state lives only in Lua.

**Invariants to preserve when changing either side**
- The HTTP contract (`GET /poll`, `POST /start|/stop|/cancel`, and the `phase`/`levels`/`text`/`error` fields) is the only interface between the two. Changing a field name means changing both files.
- Tuning constants sit at the top of each file. `PORT` is duplicated (8737 in both files) and must match. `PANEL_W/H` and `N_BARS` are Lua-only; `MODEL_ID`, `SAMPLE_RATE`, `LEVEL_NORM`, and `MAX_RECORDING_SECS` are Python-only.
- Output is restored on every path that ends a recording. If you add a new way to end one, call `restoreOutput()` there.

## Setup context

Setup, Hammerspoon wiring, and permissions (Accessibility for Hammerspoon, Microphone for the terminal running the daemon) are documented in `README.md`. The model (`mlx-community/parakeet-tdt-0.6b-v3`, ~1.2 GB) downloads on first daemon start. `roadmap.md` lists planned work.
