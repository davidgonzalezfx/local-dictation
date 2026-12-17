# /// script
# requires-python = ">=3.10"
# dependencies = ["mlx-whisper", "sounddevice", "numpy"]
# ///
"""
Own-dictation daemon, Whisper variant: warm whisper-large-v3-turbo (4-bit) + mic capture.
Serves the same HTTP API on 127.0.0.1:8737 used by the Hammerspoon popup, so
dictation.lua works unchanged.

  GET  /poll   -> {"phase", "levels", "text", "error"}
  POST /start  -> begin recording
  POST /stop   -> stop recording, transcribe (in worker thread)
  POST /cancel -> discard current recording

Experimental alternative to own-dictation.py (Parakeet). Both bind 8737, so
run only one at a time: stop the other first (pkill -f own-dictation.py).

All MLX work (model load + inference) happens in ONE worker thread —
MLX streams are thread-local, so mixing threads breaks inference.
"""

import json
import os
import queue
import threading
import tempfile
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import sounddevice as sd

MODEL_ID = "mlx-community/whisper-large-v3-turbo-q4"
SAMPLE_RATE = 16000
PORT = 8737
LEVELS_LEN = 64
LEVEL_NORM = 3000.0  # int16 RMS that maps to a full-scale bar
MAX_RECORDING_SECS = 300  # safety net: auto-stop a runaway recording

lock = threading.Lock()
state = {"phase": "idle", "levels": [0.0] * LEVELS_LEN, "text": "", "error": ""}
blocks: list[np.ndarray] = []
stream: sd.InputStream | None = None
safety_timer: threading.Timer | None = None
jobs: queue.Queue[str | None] = queue.Queue()


def audio_cb(indata, frames, time_info, status) -> None:
    with lock:
        if state["phase"] != "recording":
            return
        blocks.append(indata.copy())
        rms = float(np.sqrt(np.mean(indata.astype(np.float32) ** 2)))
        level = min(1.0, rms / LEVEL_NORM)
        levels = state["levels"]
        levels.pop(0)
        levels.append(level)


def transcribe_path(path: str) -> str:
    """Transcribe a WAV file. mlx_whisper caches the loaded model per repo id."""
    import mlx.core as mx
    import mlx_whisper

    result = mlx_whisper.transcribe(
        path, path_or_hf_repo=MODEL_ID, language=None  # auto-detect language
    )
    mx.clear_cache()  # return freed GPU buffers to the OS; keeps idle footprint low
    return result["text"].strip()


def warmup() -> None:
    """Load the model now (first run downloads it) so the first dictation is fast."""
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(tmp.name, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * SAMPLE_RATE)  # 1 s of silence
    try:
        transcribe_path(tmp.name)  # output ignored; Whisper may hallucinate on silence
    finally:
        os.unlink(tmp.name)


def worker() -> None:
    """Single thread owning all MLX work: model load, then transcribe jobs."""
    import mlx.core as mx

    try:
        mx.set_default_device(mx.gpu)
        print(f"loading {MODEL_ID} (first run downloads ~0.5 GB)...", flush=True)
        warmup()
        print("model ready", flush=True)
    except Exception as exc:  # noqa: BLE001
        with lock:
            state.update(error=f"model load failed: {exc}")
        print(f"model load failed: {exc}", flush=True)
        return

    while True:
        path = jobs.get()
        if path is None:
            break
        try:
            text = transcribe_path(path)
            os.unlink(path)
            with lock:
                state.update(phase="idle", text=text)
            print(f"transcribed: {text[:60]!r}", flush=True)
        except Exception as exc:  # noqa: BLE001
            try:
                os.unlink(path)
            except OSError:
                pass
            with lock:
                state.update(phase="idle", error=str(exc))


def _arm_safety_timer() -> None:
    """One live safety timer at a time; cancelled by stop()/cancel()."""
    global safety_timer
    cancel_safety_timer()
    safety_timer = threading.Timer(MAX_RECORDING_SECS, _auto_stop)
    safety_timer.daemon = True
    safety_timer.start()


def cancel_safety_timer() -> None:
    global safety_timer
    if safety_timer:
        safety_timer.cancel()
        safety_timer = None


def start() -> bool:
    global stream
    with lock:
        phase = state["phase"]
    if phase == "transcribing":
        return False
    if phase == "recording":
        cancel()  # stale session: drop it and start fresh
    with lock:
        state.update(phase="recording", text="", error="")
        state["levels"] = [0.0] * LEVELS_LEN
        blocks.clear()
    stream = sd.InputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16",
        blocksize=800, callback=audio_cb,
    )
    stream.start()
    _arm_safety_timer()
    return True


def stop() -> bool:
    global stream
    cancel_safety_timer()
    with lock:
        if state["phase"] != "recording":
            return False
        state["phase"] = "transcribing"
        data = b"".join(b.tobytes() for b in blocks)
        blocks.clear()
    if stream:
        stream.stop()
        stream.close()
        stream = None

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(tmp.name, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(data)
    jobs.put(tmp.name)
    return True


def _auto_stop() -> None:
    with lock:
        if state["phase"] != "recording":
            return
    stop()


def cancel() -> None:
    global stream
    cancel_safety_timer()
    with lock:
        phase = state["phase"]
    if phase == "recording" and stream:
        stream.stop()
        stream.close()
        stream = None
    with lock:
        blocks.clear()
        state.update(phase="idle", text="", error="", levels=[0.0] * LEVELS_LEN)


class Handler(BaseHTTPRequestHandler):
    def _json(self, obj, code=200) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/poll":
            with lock:
                self._json({
                    "phase": state["phase"],
                    "levels": list(state["levels"]),
                    "text": state["text"],
                    "error": state["error"],
                })
        else:
            self._json({"ok": False}, 404)

    def do_POST(self) -> None:
        if self.path == "/start":
            self._json({"ok": start()})
        elif self.path == "/stop":
            self._json({"ok": stop()})
        elif self.path == "/cancel":
            cancel()
            self._json({"ok": True})
        else:
            self._json({"ok": False}, 404)

    def log_message(self, *args) -> None:  # silence request logging
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = True  # rebind cleanly after quick restarts


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    print(f"daemon listening on http://127.0.0.1:{PORT}", flush=True)
    Server(("127.0.0.1", PORT), Handler).serve_forever()
