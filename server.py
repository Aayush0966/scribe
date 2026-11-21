"""scribe — live meeting transcription, free and offline.

Two PipeWire sources (your mic + the meeting audio) are streamed through
NVIDIA Nemotron Speech Streaming 0.6B (sherpa-onnx, true streaming:
partials update every 560ms chunk while people are still speaking).
Words appear in the terminal or browser as they are said.
Nothing leaves the machine.

Setup: ./install.sh, then `scribe setup`, then `scribe live`.
Run directly: ./run.sh  ->  http://127.0.0.1:8899

Audio devices come from config.toml (written by `scribe setup`).
Port comes from config.toml or the SCRIBE_PORT environment variable.
"""
from __future__ import annotations

import asyncio
import os
import queue
import subprocess
import threading
import time
import tomllib
from contextlib import asynccontextmanager
from datetime import datetime
from itertools import count
from pathlib import Path

import numpy as np
import sherpa_onnx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
import uvicorn

BASE = Path(__file__).parent
MODEL_DIR = BASE / "models" / "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
TRANSCRIPTS_DIR = BASE / "transcripts"
SAMPLE_RATE = 16000
CHUNK_SAMPLES = 1600  # 0.1s of audio per read


def load_config() -> dict:
    """config.toml (written by `scribe setup`) + SCRIBE_PORT env override."""
    cfg = {"port": 8899, "mic_device": None, "sys_device": None}
    path = BASE / "config.toml"
    if path.exists():
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
            for key in cfg:
                if key in data:
                    cfg[key] = data[key]
        except Exception:  # noqa: BLE001 — a broken config falls back to defaults
            pass
    try:
        cfg["port"] = int(os.environ.get("SCRIBE_PORT", cfg["port"]))
    except ValueError:
        cfg["port"] = 8899
    return cfg


CONFIG = load_config()
PORT = CONFIG["port"]
MIC_DEVICE = CONFIG["mic_device"] or None
SYS_DEVICE = CONFIG["sys_device"] or None


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(broadcaster())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)
clients: set[WebSocket] = set()
events: queue.Queue = queue.Queue()

# --- shared state -----------------------------------------------------------
lines: list[dict] = []          # committed: {t, speaker, text}
partials: dict[str, str] = {}   # speaker -> live partial text
running = False
start_time: float | None = None
transcript_file: Path | None = None
recognizer: sherpa_onnx.OnlineRecognizer | None = None
recognizer_lock = threading.Lock()
decode_lock = threading.Lock()  # serialize decode_stream across the 2 streams
state_lock = threading.Lock()
workers: list[threading.Thread] = []
procs: list[subprocess.Popen] = []


def fmt_ts(seconds: float) -> str:
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m}:{s:02d}"


def broadcast(event: dict) -> None:
    events.put(event)


def get_recognizer() -> sherpa_onnx.OnlineRecognizer:
    global recognizer
    with recognizer_lock:
        if recognizer is None:
            if not (MODEL_DIR / "tokens.txt").exists():
                raise FileNotFoundError(
                    f"model not found in {MODEL_DIR} — run ./install.sh to download it"
                )
            recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
                tokens=str(MODEL_DIR / "tokens.txt"),
                encoder=str(MODEL_DIR / "encoder.int8.onnx"),
                decoder=str(MODEL_DIR / "decoder.int8.onnx"),
                joiner=str(MODEL_DIR / "joiner.int8.onnx"),
                num_threads=4,
                sample_rate=SAMPLE_RATE,
                feature_dim=80,
                enable_endpoint_detection=True,
                rule1_min_trailing_silence=2.4,
                rule2_min_trailing_silence=1.2,
                rule3_min_utterance_length=20.0,
                decoding_method="greedy_search",
                model_type="nemo",
                provider="cpu",
            )
        return recognizer


def commit_line(speaker: str, text: str) -> None:
    text = text.strip()
    if not text:
        return
    t = time.time() - (start_time or time.time())
    line = {"t": t, "speaker": speaker, "text": text}
    with state_lock:
        lines.append(line)
        if transcript_file is not None:
            with open(transcript_file, "a", encoding="utf-8") as f:
                who = "You" if speaker == "you" else "Other person"
                f.write(f"[{fmt_ts(t)}] {who}: {text}\n")
    broadcast({"type": "final", **line})


def worker(speaker: str, device: str) -> None:
    rec = get_recognizer()
    try:
        proc = subprocess.Popen(
            ["parec", "--raw", "--format=s16le", "--rate=16000",
             "--channels=1", "-d", device],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
    except Exception as e:  # noqa: BLE001
        broadcast({"type": "error", "message": f"{speaker}: cannot start audio capture: {e}"})
        return
    with state_lock:
        procs.append(proc)
    stream = rec.create_stream()
    last_text = ""
    try:
        while running and proc.poll() is None:
            data = proc.stdout.read(CHUNK_SAMPLES * 2)
            if len(data) < CHUNK_SAMPLES * 2:
                break
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
            stream.accept_waveform(SAMPLE_RATE, samples)
            with decode_lock:
                while rec.is_ready(stream):
                    rec.decode_stream(stream)
            text = rec.get_result(stream)
            if text != last_text:
                last_text = text
                with state_lock:
                    partials[speaker] = text
                broadcast({"type": "partial", "speaker": speaker, "text": text})
            if rec.is_endpoint(stream):
                if text:
                    commit_line(speaker, text)
                rec.reset(stream)
                last_text = ""
                with state_lock:
                    partials.pop(speaker, None)
                broadcast({"type": "partial", "speaker": speaker, "text": ""})
    finally:
        # Flush whatever is left in this stream as a final line.
        try:
            stream.input_finished()
            with decode_lock:
                while rec.is_ready(stream):
                    rec.decode_stream(stream)
            text = rec.get_result(stream)
            if text:
                commit_line(speaker, text)
        except Exception:  # noqa: BLE001
            pass
        with state_lock:
            partials.pop(speaker, None)
        broadcast({"type": "partial", "speaker": speaker, "text": ""})
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


def broadcast_state() -> None:
    broadcast({
        "type": "state",
        "running": running,
        "started_at": start_time,
    })


def create_transcript(stamp: str) -> Path:
    day_dir = TRANSCRIPTS_DIR / stamp[:10]
    day_dir.mkdir(parents=True, exist_ok=True)
    for number in count(1):
        suffix = "" if number == 1 else f"-{number:02d}"
        path = day_dir / f"{stamp}{suffix}.txt"
        try:
            file = path.open("x", encoding="utf-8")
        except FileExistsError:
            continue
        with file:
            file.write(f"Live transcript — {stamp}\n")
            file.write("Engine: NVIDIA Nemotron Speech Streaming 0.6B (sherpa-onnx, local)\n\n")
        return path


def do_start() -> dict:
    global running, start_time, transcript_file
    with state_lock:
        if running:
            return {"running": True}
        if not MIC_DEVICE or not SYS_DEVICE:
            return {
                "running": False,
                "error": "no audio devices configured — run `scribe setup` first",
            }
        started = time.time()
        stamp = datetime.fromtimestamp(started).strftime("%Y-%m-%d_%H-%M")
        try:
            path = create_transcript(stamp)
        except OSError as exc:
            return {"running": False, "error": f"could not create transcript: {exc}"}
        transcript_file = path
        start_time = started
        lines.clear()
        partials.clear()
        running = True
    broadcast_state()
    workers.clear()
    procs.clear()
    for speaker, device in (("you", MIC_DEVICE), ("boss", SYS_DEVICE)):
        t = threading.Thread(target=worker, args=(speaker, device), daemon=True)
        t.start()
        workers.append(t)
    return {"running": True}


def do_stop() -> dict:
    global running, start_time
    with state_lock:
        if not running:
            return {"running": False}
        running = False
        start_time = None
    for p in list(procs):
        if p.poll() is None:
            p.terminate()
    for t in workers:
        t.join(timeout=5)
    with state_lock:
        procs.clear()
        workers.clear()
    broadcast_state()
    return {"running": False}


# --- HTTP + WebSocket -------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse(BASE / "index.html")


@app.get("/state")
async def state():
    with state_lock:
        return {
            "running": running,
            "started_at": start_time,
            "lines": len(lines),
        }


@app.post("/toggle")
async def toggle():
    if running:
        return do_stop()
    try:
        get_recognizer()
    except Exception as e:  # noqa: BLE001
        return {"running": False, "error": str(e)}
    return do_start()


@app.post("/start")
async def start():
    try:
        get_recognizer()
    except Exception as e:  # noqa: BLE001
        return {"running": False, "error": str(e)}
    return do_start()


@app.post("/stop")
async def stop():
    return do_stop()


@app.get("/transcript")
async def transcript():
    with state_lock:
        text = "\n".join(
            f"[{fmt_ts(l['t'])}] {'You' if l['speaker'] == 'you' else 'Other person'}: {l['text']}"
            for l in lines
        )
    return PlainTextResponse(text)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        await ws.send_json({"type": "state", "running": running, "started_at": start_time})
        with state_lock:
            await ws.send_json({"type": "history", "lines": list(lines)})
            for speaker, text in partials.items():
                if text:
                    await ws.send_json({"type": "partial", "speaker": speaker, "text": text})
        while True:
            await ws.receive_text()  # keepalive; client sends nothing
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)


async def broadcaster() -> None:
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            await asyncio.sleep(0.02)
            continue
        dead = []
        for ws in list(clients):
            try:
                await ws.send_json(event)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            clients.discard(ws)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
