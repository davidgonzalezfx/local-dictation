# /// script
# requires-python = ">=3.10"
# dependencies = ["parakeet-mlx", "sounddevice", "numpy"]
# ///
"""
Own-dictation daemon: warm Parakeet v3 (open weights) + mic capture.
Serves a tiny HTTP API on 127.0.0.1:8737 used by the Hammerspoon popup.

  GET  /poll   -> {"phase", "levels", "text", "error"}
  POST /start  -> begin recording
  POST /stop   -> stop recording, transcribe (in worker thread)
  POST /cancel -> discard current recording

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

MODEL_ID = "mlx-community/parakeet-tdt-0.6b-v3"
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


def worker() -> None:
    """Single thread owning all MLX work: model load, then transcribe jobs."""
    import mlx.core as mx
    from parakeet_mlx import from_pretrained

    model = None
    try:
        mx.set_default_device(mx.gpu)
        print(f"loading {MODEL_ID} (first run downloads ~1.2 GB)...", flush=True)
        model = from_pretrained(MODEL_ID)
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
            result = model.transcribe(path)
            mx.clear_cache()  # return freed GPU buffers to the OS; keeps idle footprint low
            text = result.text.strip()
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
