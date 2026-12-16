# Roadmap

- [ ] **Auto-stop on silence** — levels stay ~0 for 1.5s after speech → auto-stop + transcribe (drops the second ⌃Space)
- [ ] **Self-healing daemon** — hotkey failure runs `./start.sh` automatically ("starting…")
- [ ] **Sound cues** — start/stop blips
- [ ] **Vocabulary/replacements** — editable post-transcription word map (e.g. "super whisper" → "Superwhisper")
- [ ] **Partial results** — re-decode buffer every ~1.5s while speaking (TDT isn't chunked; approximation)
- [ ] **Optional local-LLM cleanup mode** — mlx-lm post-process; only if plain output stops being enough
- [ ] **LICENSE** (MIT?) — README references it, file missing
- [ ] **README GIF** of the popup in action
- [ ] **Tag v0.1.0** after the first four items

Not doing: accounts, settings GUI, updater, model choosers, diarization.
