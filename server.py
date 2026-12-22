#!/usr/bin/env python3
"""OpenAI-compatible TTS proxy: the config's decision model (on a Lemonade server) detects the
language, then that language's TTS model speaks it with its voice, if one is set (first
language = fallback).
Each model uses its own OpenAI-compatible base `url`, or the top-level `url` if it has none.
Float WAV output is converted to 16-bit PCM WAV, the only kind Python's `wave` module (and so
Unsloth Studio's Audio page) can read."""

import io
import json
import os
import sys
import struct
import urllib.request
import wave
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG = Path(os.environ.get("CONFIG") or sys.exit("Set CONFIG to the path of your JSON config (see README.md)."))


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return r.read(), r.headers["Content-Type"]


def to_pcm16(audio):
    """Convert a float WAV (e.g. Kokoro's 32-bit float) to 16-bit PCM; return anything else as is."""
    if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        return audio
    pos, tag = 12, None
    while pos + 8 <= len(audio):
        cid, size = audio[pos:pos + 4], int.from_bytes(audio[pos + 4:pos + 8], "little")
        if cid == b"fmt ":
            tag, channels, rate, _, _, bits = struct.unpack("<HHIIHH", audio[pos + 8:pos + 24])
            if tag == 0xFFFE:  # WAVE_FORMAT_EXTENSIBLE: the real format is the SubFormat GUID's start
                tag = int.from_bytes(audio[pos + 32:pos + 34], "little")
        elif cid == b"data":
            data = audio[pos + 8:pos + 8 + size]  # streamed WAVs use size 0xFFFFFFFF: read to the end
            break
        pos += 8 + size + (size & 1)
    else:
        return audio
    if tag != 3 or bits not in (32, 64):  # 3 = IEEE float; PCM and unknown formats pass through
        return audio
    width = bits // 8
    samples = array("f" if bits == 32 else "d", data[:len(data) // width * width])
    pcm = array("h", (int(max(-1.0, min(1.0, x)) * 32767) for x in samples))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return out.getvalue()


def url_of(entry, cfg):
    """The model's own url, else the top-level default."""
    url = entry.get("url") or cfg.get("url")
    if not url:
        raise ValueError(f"no `url` for model {entry['model']!r} and no top-level `url` in config")
    return url


def pick(text, cfg):
    """Return the {"model", optional "url", optional "voice"} entry of the detected language."""
    langs, model = cfg["languages"], cfg["decision"]["model"]
    # Only the classifier matters: the matched rule id is the language, route_to is unused.
    policy = {
        "version": "1",
        "recipe": "collection.router",
        "components": [model],
        "routing": {
            "candidates": [model],
            "default_model": model,
            "classifiers": [{
                "id": "lang",
                "type": "systemone",
                "model": model,
                "question": {
                    "type": "choice",
                    "instructions": "Identify the primary language of this text.",
                    "criteria": list(langs),
                },
            }],
            "rules": [
                {"id": l, "match": {"classifier": "lang", "label": l}, "route_to": model}
                for l in langs
            ],
        },
    }
    try:
        body, _ = post(url_of(cfg["decision"], cfg) + "/routing/validate", {"policy": policy, "prompt": text})
        lang = json.loads(body)["decision"]["matched_rule"]
    except Exception as e:
        print("detection failed:", e)
        lang = None
    return langs.get(lang) or next(iter(langs.values()))


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # Studio discovers the model and its voice here
        model = {"id": "lang-tts", "audio_workflows": ["speak"], "audio_voices": ["auto"]}
        self.reply(200, json.dumps({"object": "list", "data": [model]}).encode())

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        cfg = json.loads(CONFIG.read_text())
        tts = pick(req["input"], cfg)
        try:
            url = url_of(tts, cfg)
            body = {
                "model": tts["model"],
                "input": req["input"],
                "response_format": req.get("response_format", "mp3"),
                "speed": req.get("speed", 1.0),
            }
            if tts.get("voice"):  # otherwise the model uses its default voice
                body["voice"] = tts["voice"]
            print(f"{url} {tts['model']}/{tts.get('voice', '(default)')}: {req['input'][:60]!r}")
            audio, ctype = post(url + "/audio/speech", body)
            if body["response_format"] == "wav":
                audio, ctype = to_pcm16(audio), "audio/wav"
            self.reply(200, audio, ctype)
        except Exception as e:
            self.reply(502, json.dumps({"error": {"message": str(e)}}).encode())


ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT", 9095))), Handler).serve_forever()
