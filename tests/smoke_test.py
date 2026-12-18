"""Smoke test: stream the model's bundled test wav through the Nemotron
online recognizer in small chunks, exactly like the live server does.
Prints partials + final, then compares with the reference transcript.

Run: .venv/bin/python tests/smoke_test.py   (after ./install.sh)
"""
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx

MODEL = Path(__file__).resolve().parent.parent / "models" / "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
WAV = MODEL / "test_wavs" / "0.wav"

recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
    tokens=str(MODEL / "tokens.txt"),
    encoder=str(MODEL / "encoder.int8.onnx"),
    decoder=str(MODEL / "decoder.int8.onnx"),
    joiner=str(MODEL / "joiner.int8.onnx"),
    num_threads=4,
    sample_rate=16000,
    feature_dim=80,
    enable_endpoint_detection=True,
    rule1_min_trailing_silence=2.4,
    rule2_min_trailing_silence=1.2,
    rule3_min_utterance_length=20.0,
    decoding_method="greedy_search",
    model_type="nemo",
    provider="cpu",
)
print("recognizer loaded")

with wave.open(str(WAV)) as w:
    assert w.getframerate() == 16000, w.getframerate()
    assert w.getnchannels() == 1, w.getnchannels()
    frames = w.readframes(w.getnframes())
samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
print(f"wav: {len(samples) / 16000:.2f}s, {len(samples)} samples")

stream = recognizer.create_stream()
chunk = 1600  # 0.1s
last_partial = ""
for i in range(0, len(samples), chunk):
    stream.accept_waveform(16000, samples[i : i + chunk])
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    text = recognizer.get_result(stream)
    if text != last_partial:
        print(f"partial: {text!r}")
        last_partial = text
    if recognizer.is_endpoint(stream):
        print(f"ENDPOINT -> final: {text!r}")
        recognizer.reset(stream)
        last_partial = ""

stream.input_finished()
while recognizer.is_ready(stream):
    recognizer.decode_stream(stream)
final = recognizer.get_result(stream)
print(f"FINAL: {final!r}")
print("expected:", (MODEL / "test_wavs" / "trans.txt").read_text().strip())
