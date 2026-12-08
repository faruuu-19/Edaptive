"""Loopback-only speech-to-text for a child's spoken answer.

Audio arrives as raw 16 kHz mono PCM16 in the request body, is transcribed in memory and is
then dropped. Nothing is written to disk, logged or added to the session log. Every request
is checked against the parent's microphone consent on the local backend before any audio is
read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

SAMPLE_RATE = 16_000
MAX_SECONDS = 30
MAX_BYTES = MAX_SECONDS * SAMPLE_RATE * 2
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
DEFAULT_MODEL_DIR = Path.home() / "edaptive-speech/models/base.en"


def decode_pcm16(body: bytes) -> array:
    """Little-endian PCM16 bytes to float32 samples in [-1, 1), kept in memory only."""
    if not body or len(body) % 2:
        raise ValueError("Audio must be whole 16-bit samples.")
    ints = array("h", body)
    if sys.byteorder == "big":
        ints.byteswap()
    return array("f", (s / 32768.0 for s in ints))


def backend_consent(backend_url: str, timeout: float = 3.0):
    """Returns check(student_id, cookie): None when the microphone is allowed, else an HTTP status.

    The child's own session cookie is forwarded, so the backend decides who is signed in and
    whether this is their profile, exactly as it does for the browser.
    """
    base = urlparse(backend_url)
    if base.scheme != "http" or base.hostname not in LOCAL_HOSTS:
        raise ValueError("The consent check must use the local backend.")

    def check(student_id: str, cookie: str | None) -> int | None:
        url = f"{backend_url.rstrip('/')}/api/consent/{student_id}/device-input"
        request = urllib.request.Request(url, headers={"Cookie": cookie} if cookie else {})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                allowed = json.loads(response.read()).get("microphone") is True
        except urllib.error.HTTPError as error:
            return error.code if error.code in (401, 403, 404) else 503
        except (OSError, ValueError, AttributeError):
            return 503  # backend down or an unexpected answer: never transcribe
        return None if allowed else 403

    return check


class WhisperTranscriber:
    """faster-whisper base.en on the CPU, loaded once from a local folder."""

    def __init__(self, model_dir: Path):
        from faster_whisper import WhisperModel

        self.lock = threading.Lock()
        self.model = WhisperModel(
            str(model_dir), device="cpu", compute_type="int8", local_files_only=True
        )
        self.transcribe(array("f", [0.0]) * SAMPLE_RATE)  # warm up before the first child speaks

    def transcribe(self, samples: array) -> str:
        import numpy as np

        audio = np.frombuffer(samples, dtype=np.float32)
        segments, _info = self.model.transcribe(
            audio,
            language="en",
            beam_size=3,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments).strip()


def handler_for(check_consent, transcriber):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 15  # seconds per socket read, so a stalled client cannot hold the model

        def log_message(self, *_args):
            pass  # The default log line has the path, which holds the student id.

        def reply(self, status: int, data: dict, headers: dict | None = None):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def refuse(self, status: int, detail: str, headers: dict | None = None):
            # Discard an unread body of allowed size unseen, so the client gets this answer
            # instead of a reset connection. Larger bodies are not read at all.
            try:
                remaining = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                remaining = MAX_BYTES + 1
            if 0 < remaining <= MAX_BYTES:
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            self.close_connection = True
            self.reply(status, {"detail": detail}, {"Connection": "close", **(headers or {})})

        def valid_origin(self) -> bool:
            origin = self.headers.get("Origin")
            return not origin or urlparse(origin).hostname in LOCAL_HOSTS

        def do_GET(self):
            if urlparse(self.path).path == "/health":
                return self.reply(200, {"ready": True, "model": "base.en"})
            self.reply(404, {"detail": "Unknown endpoint."})

        def do_POST(self):
            started = time.perf_counter()
            status = self.handle_transcribe(started)
            # Only the outcome, size and time: never the audio, the words or who spoke.
            print(
                f"transcribe status={status} bytes={self.headers.get('Content-Length', '0')}"
                f" elapsed_ms={round((time.perf_counter() - started) * 1000)}",
                file=sys.stderr,
                flush=True,
            )

        def handle_transcribe(self, started: float) -> int:
            parts = urlparse(self.path).path.strip("/").split("/")
            if len(parts) != 2 or parts[0] != "transcribe":
                self.refuse(404, "Unknown endpoint.")
                return 404
            try:
                student_id = str(uuid.UUID(parts[1]))
            except ValueError:
                self.refuse(400, "Invalid student id.")
                return 400
            if not self.valid_origin():
                self.refuse(403, "Local use only.")
                return 403
            content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip()
            if content_type != "application/octet-stream":
                self.refuse(415, "Send raw 16 kHz mono PCM16 audio.")
                return 415
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0:
                self.refuse(400, "No audio was sent.")
                return 400
            if length > MAX_BYTES:
                self.refuse(413, f"Audio longer than {MAX_SECONDS} seconds.")
                return 413
            if length % 2:
                self.refuse(400, "Audio must be whole 16-bit samples.")
                return 400

            refused = check_consent(student_id, self.headers.get("Cookie"))
            if refused is not None:
                detail = {
                    401: "Sign in first.",
                    403: "The microphone is not allowed.",
                    404: "Profile not found.",
                }.get(refused, "Could not check permission.")
                self.refuse(refused, detail)
                return refused

            if not transcriber.lock.acquire(blocking=False):
                self.refuse(503, "Still listening to the last answer.", {"Retry-After": "1"})
                return 503
            try:
                try:
                    body = self.rfile.read(length)
                except OSError:  # includes the socket timeout: the client stalled mid-body
                    self.close_connection = True
                    try:
                        self.reply(408, {"detail": "The audio did not arrive in time."},
                                   {"Connection": "close"})
                    except OSError:
                        pass
                    return 408
                if len(body) != length:
                    self.close_connection = True
                    self.reply(400, {"detail": "The audio was cut short."}, {"Connection": "close"})
                    return 400
                samples = decode_pcm16(body)
                text = transcriber.transcribe(samples)
            except Exception:
                self.reply(500, {"detail": "Could not transcribe."})
                return 500
            finally:
                transcriber.lock.release()
            audio_ms = round(len(samples) * 1000 / SAMPLE_RATE)
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            self.reply(200, {"text": text, "audio_ms": audio_ms, "elapsed_ms": elapsed_ms})
            return 200

    return Handler


def main():
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument(
        "--backend-url", default=os.environ.get("BACKEND_URL", "http://127.0.0.1:8000")
    )
    args = parser.parse_args()
    check = backend_consent(args.backend_url)
    transcriber = WhisperTranscriber(args.model_dir)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(check, transcriber))
    print(f"Local speech-to-text ready at http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
