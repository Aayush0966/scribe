# scribe

**Live:** https://scribe.lowkeybuilds.dev

Live meeting transcription, in your terminal. Words appear as they're said —
no chunks, no waiting, no upload, no account, no subscription.

Your mic is **You**, the meeting audio is **Other person**. When the call ends you
have the whole transcript as a plain-text file, organized by date.

A free, offline alternative to Otter, Tactiq, and Fathom — for the meetings
where you don't want a bot joining the call and your audio going to
someone else's cloud.

## How it works

Two `parec` streams from PipeWire — your mic and the monitor of whatever
your call plays on — are decoded live by NVIDIA **Nemotron Speech
Streaming 0.6B** (int8, CPU) through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).
It is a true streaming transducer: partial words show up ~half a second
after they're spoken, and lines finalize shortly after a pause. Everything
runs on your machine. Audio never leaves it.

## Requirements

- **Linux with PipeWire** (and `parec` / `pactl`). macOS and Windows are
  not supported in v1 — they need different audio capture.
- Python 3.11+
- ~650 MB disk for the speech model (downloaded once by the installer)
- A microphone and speakers/headphones. No GPU needed — the model runs on CPU.

## Install

```bash
git clone https://github.com/Aayush0966/scribe.git
cd scribe
./install.sh
```

Then pick your audio devices once:

```bash
scribe setup
```

And start a meeting:

```bash
scribe live
```

## Commands

| Command | What it does |
|---|---|
| `scribe setup` | Pick your mic + meeting-audio sources (writes `config.toml`) |
| `scribe live` | Start recording if needed, then stream the transcript live |
| `scribe attach` | Stream the live transcript without starting anything |
| `scribe status` | Show whether the server is recording |
| `scribe start` / `scribe stop` | Start / stop recording |
| `scribe today` | Print today's transcript(s) |
| `scribe list` | List saved transcripts grouped by date |
| `scribe show [date\|file]` | Print a saved transcript (default: latest) |
| `scribe copy [date\|file]` | Copy the live transcript in full (default) or a saved one |

Closing the terminal (Ctrl+C) only stops watching — recording keeps going
on the server. `scribe stop` stops it for real.

There's also a web view at http://127.0.0.1:8899 — same live transcript,
with click-a-line-to-copy. The port can be changed in `config.toml` or with
the `SCRIBE_PORT` environment variable.

## Transcripts

Every session auto-saves to `transcripts/YYYY-MM-DD/YYYY-MM-DD_HH-MM.txt`.
Additional sessions started in the same minute get a numeric suffix
(`-02`, `-03`, and so on) so earlier recordings are preserved.
They are yours, on your disk, and are never uploaded anywhere.

## Project layout

- `server.py` — FastAPI + WebSocket server, two recognizer threads
- `scribe` — the terminal CLI
- `index.html` — the web view
- `install.sh` — venv, dependencies, model download, `~/.local/bin` symlink
- `tests/` — `test_transcripts.py` (unit tests, no audio needed) and `smoke_test.py`
  (streams the model's bundled test wav through the recognizer)
- `config.example.toml` — audio devices + port (copy to `config.toml` or run `scribe setup`)

## Uninstall

```bash
rm ~/.local/bin/scribe
rm -rf /path/to/scribe
```

## License

MIT — see [LICENSE](LICENSE). The speech model is NVIDIA's Nemotron
Speech Streaming 0.6B under the [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/).
