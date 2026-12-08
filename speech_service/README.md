# speech_service: local speech-to-text, Track C (Ibrahim)

Turns a child's short spoken answer into text on this computer, with faster-whisper `base.en` on the CPU (int8, English only). It runs as its own small process on `127.0.0.1:8768`, not in the browser and not inside the backend.

## Privacy

- Audio arrives in the request body, is transcribed in memory and is then dropped. It is never written to disk, and the words are never logged or added to the session log.
- The log has one line per request: status, size in bytes and time taken. No words, audio or student ids.
- Every request is checked against the parent's microphone consent before any audio is read. The service forwards the request's `Cookie` header to the local backend's `GET /api/consent/{student_id}/device-input` and needs `microphone: true`. The backend decides who is signed in and whether this is their profile.
- After setup nothing touches the network except the local backend. The model loads from a local folder with `local_files_only=True` and `HF_HUB_OFFLINE=1`.

## Set up once (online)

The environment and model live outside the repo, in `~/edaptive-speech`. From the repo root:

```sh
uv venv ~/edaptive-speech/venv --python 3.12
VIRTUAL_ENV=~/edaptive-speech/venv uv pip install -r speech_service/requirements.txt
~/edaptive-speech/venv/bin/python -B -m speech_service.download_model
```

This is the only step that downloads anything. It uses about 190 MB for the venv and 140 MB for the model (`~/edaptive-speech/models/base.en`).

## Start

From the repo root, with the backend running on port 8000:

```sh
~/edaptive-speech/venv/bin/python -B -m speech_service.service
```

Options: `--model-dir` (default `~/edaptive-speech/models/base.en`), `--port` (default 8768), `--backend-url` (default `BACKEND_URL` or `http://127.0.0.1:8000`, loopback only). When the QA app uses port 8010, pass `--backend-url http://127.0.0.1:8010`. The model is loaded and warmed up before the first request.

The browser never calls this service directly. It posts to the frontend's same-origin `/speech-api/transcribe/{student_id}` route, which forwards the session cookie here. Set `EDAPTIVE_SPEECH_URL` on the frontend if the service is on another local port.

## API

`GET /health` gives `{"ready": true, "model": "base.en"}`.

`POST /transcribe/{student_id}` with `Content-Type: application/octet-stream` and a body of raw PCM16, little-endian, mono, 16 kHz.

| Answer | When |
|---|---|
| 200 `{"text": "...", "audio_ms": n, "elapsed_ms": n}` | Done. `text` is `""` for silence or noise. |
| 400 | Not a uuid, empty body, or an odd number of bytes |
| 401, 403, 404 | Passed through from the backend consent check. 403 also when the microphone is not allowed |
| 413 | More than 30 seconds of audio |
| 415 | Wrong content type |
| 503 | Backend unreachable (consent cannot be checked), or the model is busy with another answer (`Retry-After: 1`) |

Requests are not queued: the model handles one answer at a time.

## Checks

```sh
python3 -B -m unittest speech_service.test_service          # no model or venv needed
~/edaptive-speech/venv/bin/python -B -m speech_service.smoke_test --scratch /tmp/edaptive-speech-smoke
```

The unit tests use fakes for the model and the backend, and fail if `service.py` writes files, uses `tempfile` or `wave`, or logs words. The smoke test makes a sentence with macOS `say`, converts it with ffmpeg, transcribes it with the real model and deletes the scratch audio.
