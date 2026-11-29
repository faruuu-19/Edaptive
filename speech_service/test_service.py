"""Runs with plain python3: fakes stand in for the model and the backend."""

import http.client
import json
import re
import struct
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .service import MAX_BYTES, backend_consent, decode_pcm16, handler_for

KID = "6f1c2b9e-0d3a-4c55-8a71-2b9c8f0e4d11"
OCTET = {"Content-Type": "application/octet-stream"}


class FakeTranscriber:
    def __init__(self, text="seven plus three is ten"):
        self.lock = threading.Lock()
        self.text = text
        self.calls = []

    def transcribe(self, samples):
        self.calls.append(len(samples))
        return self.text


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


class PcmTests(unittest.TestCase):
    def test_little_endian_pcm16_becomes_floats(self):
        body = struct.pack("<4h", 0, 16384, -32768, 32767)
        self.assertEqual(list(decode_pcm16(body))[:3], [0.0, 0.5, -1.0])
        self.assertAlmostEqual(decode_pcm16(body)[3], 32767 / 32768, places=6)

    def test_empty_or_odd_audio_is_rejected(self):
        for body in (b"", b"\0\0\0"):
            with self.assertRaises(ValueError):
                decode_pcm16(body)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.order = []
        self.consent = None
        self.seen_cookie = []
        self.transcriber = FakeTranscriber()
        original = self.transcriber.transcribe

        def transcribe(samples):
            self.order.append("transcribe")
            return original(samples)

        self.transcriber.transcribe = transcribe

        def check(student_id, cookie):
            self.order.append("consent")
            self.seen_cookie.append(cookie)
            return self.consent

        self.server, self.thread = serve(handler_for(check, self.transcriber))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def post(self, body=b"\0\0" * 1600, path=f"/transcribe/{KID}", headers=OCTET):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request("POST", path, body, headers)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, (json.loads(data) if data else None), response

    def test_transcribes_after_consent_and_reports_timing(self):
        status, data, _ = self.post(headers={**OCTET, "Cookie": "edaptive_session=abc"})
        self.assertEqual(status, 200)
        self.assertEqual(data["text"], "seven plus three is ten")
        self.assertEqual(data["audio_ms"], 100)
        self.assertIsInstance(data["elapsed_ms"], int)
        self.assertEqual(self.order, ["consent", "transcribe"])
        self.assertEqual(self.seen_cookie, ["edaptive_session=abc"])

    def test_bad_requests_never_reach_consent_or_the_model(self):
        cases = [
            ({"headers": {"Content-Type": "application/json"}}, 415),
            ({"headers": {}}, 415),
            ({"body": b""}, 400),
            ({"body": b"\0\0\0"}, 400),
            ({"path": "/transcribe/not-a-uuid"}, 400),
            ({"path": f"/transcribe/{KID}/extra"}, 404),
            ({"path": "/narrate"}, 404),
            ({"headers": {**OCTET, "Origin": "https://example.com"}}, 403),
        ]
        for kwargs, expected in cases:
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.post(**kwargs)[0], expected)
        self.assertEqual(self.order, [])

    def test_more_than_thirty_seconds_is_too_long_and_is_not_read(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.putrequest("POST", f"/transcribe/{KID}")
        connection.putheader("Content-Type", "application/octet-stream")
        connection.putheader("Content-Length", str(MAX_BYTES + 2))
        connection.endheaders()  # headers only: the answer must not wait for the body
        response = connection.getresponse()
        self.assertEqual(response.status, 413)
        connection.close()
        self.assertEqual(self.order, [])
        self.assertEqual(self.post(body=b"\0" * MAX_BYTES)[0], 200)

    def test_backend_refusals_pass_through_and_nothing_is_transcribed(self):
        for refused in (401, 403, 404, 503):
            with self.subTest(refused=refused):
                self.consent = refused
                self.assertEqual(self.post()[0], refused)
        self.assertEqual(self.transcriber.calls, [])

    def test_busy_model_answers_503_with_retry_after(self):
        self.transcriber.lock.acquire()
        try:
            status, _, response = self.post()
        finally:
            self.transcriber.lock.release()
        self.assertEqual(status, 503)
        self.assertEqual(response.getheader("Retry-After"), "1")
        self.assertEqual(self.transcriber.calls, [])

    def test_stalled_body_times_out_and_frees_the_model(self):
        handler = handler_for(lambda _id, _cookie: None, self.transcriber)
        fast = type("FastHandler", (handler,), {"timeout": 0.3})
        server, thread = serve(fast)
        try:
            for partial in (b"", b"\0\0" * 10):
                with self.subTest(partial=len(partial)):
                    connection = http.client.HTTPConnection(
                        "127.0.0.1", server.server_port, timeout=5
                    )
                    connection.putrequest("POST", f"/transcribe/{KID}")
                    connection.putheader("Content-Type", "application/octet-stream")
                    connection.putheader("Content-Length", "3200")
                    connection.endheaders(partial or None)  # then stall: the rest never comes
                    self.assertEqual(connection.getresponse().status, 408)
                    connection.close()
                    # The server thread frees the model just after it sends the 408, so allow
                    # it a moment instead of racing it.
                    self.assertTrue(self.transcriber.lock.acquire(timeout=2))
                    self.transcriber.lock.release()
            self.assertEqual(self.transcriber.calls, [])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_silence_returns_empty_text(self):
        self.transcriber.text = ""
        self.assertEqual(self.post()[1]["text"], "")

    def test_health(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request("GET", "/health")
        self.assertEqual(connection.getresponse().status, 200)
        connection.close()


class FakeBackend:
    """A stand-in for GET /api/consent/{id}/device-input on the local backend."""

    def __init__(self):
        self.status, self.body, self.cookies = 200, {"camera": False, "microphone": True}, []
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                backend.cookies.append((self.path, self.headers.get("Cookie")))
                data = json.dumps(backend.body).encode()
                self.send_response(backend.status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server, self.thread = serve(Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class ConsentTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.check = backend_consent(self.backend.url)

    def tearDown(self):
        self.backend.close()

    def test_microphone_allowed_and_cookie_forwarded(self):
        self.assertIsNone(self.check(KID, "edaptive_session=abc"))
        self.assertEqual(
            self.backend.cookies, [(f"/api/consent/{KID}/device-input", "edaptive_session=abc")]
        )

    def test_microphone_not_allowed_is_403(self):
        self.backend.body = {"camera": True, "microphone": False}
        self.assertEqual(self.check(KID, None), 403)

    def test_backend_statuses_pass_through(self):
        for status in (401, 403, 404):
            self.backend.status, self.backend.body = status, {"detail": "no"}
            self.assertEqual(self.check(KID, None), status)
        self.backend.status = 500
        self.assertEqual(self.check(KID, None), 503)

    def test_unreachable_backend_is_503(self):
        self.backend.close()
        self.assertEqual(backend_consent(self.backend.url, timeout=1)(KID, None), 503)
        self.backend = FakeBackend()  # so tearDown has something to close

    def test_only_a_local_backend_is_accepted(self):
        for url in ("https://example.com", "http://10.0.0.5:8000"):
            with self.assertRaises(ValueError):
                backend_consent(url)


class PrivacyTests(unittest.TestCase):
    def test_service_never_writes_audio_or_text_to_disk(self):
        source = (Path(__file__).parent / "service.py").read_text()
        forbidden = [
            r"open\([^)]*['\"][wax]b?\+?['\"]",
            r"\.write_(text|bytes)\(",
            r"\btempfile\b",
            r"\bwave\b",
            r"\bsoundfile\b",
            r"\bpickle\b",
            r"\blogging\b",
        ]
        for pattern in forbidden:
            self.assertIsNone(re.search(pattern, source), pattern)

    def test_log_lines_carry_no_words_ids_or_audio(self):
        source = (Path(__file__).parent / "service.py").read_text()
        prints = re.findall(r"print\((.*?)\)\n", source, re.S)
        for call in prints:
            for name in ("text", "student_id", "samples", "self.path", "body"):
                self.assertNotIn("{" + name, call)


if __name__ == "__main__":
    unittest.main()
