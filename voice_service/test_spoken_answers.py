"""The teacher speaks her answer to a mid-lesson question in the class voice."""
import json
import threading
import time
import unittest

from voice_service import test_runtime_host


class SpokenAnswers(unittest.TestCase):
    base = test_runtime_host.ServiceTests
    setUp, tearDown, send = base.setUp, base.tearDown, base.send

    def test_answer_is_spoken_sentence_by_sentence_with_numbers_as_words(self):
        text = "Cover 2 beads. Do you have another question? Or we can keep going."
        status, body, _ = self.send("POST", "/runtime/speak", {"text": text, "voice": "am_michael"})
        self.assertEqual(status, 200)
        frames = [json.loads(line) for line in body.splitlines()]
        self.assertEqual((frames[0]["type"], frames[-1]["type"]), ("start", "done"))
        (_, spoken, voice), = self.narrator.calls
        self.assertEqual(voice, "am_michael")
        self.assertIn("two beads", " ".join(spoken))
        self.assertNotIn("2", " ".join(spoken))
        self.assertIn("Do you have another question?", " ".join(spoken))

    def test_waits_briefly_for_the_paused_lesson_audio_to_finish(self):
        # The paused lesson part may still be generating its last sentence when the child asks.
        self.narrator.lock.acquire()
        threading.Timer(0.3, self.narrator.lock.release).start()
        started = time.monotonic()
        status, _, _ = self.send("POST", "/runtime/speak", {"text": "Ten means a group of ten ones.", "voice": "af_heart"})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(time.monotonic() - started, 0.25)

    def test_bad_requests_are_refused(self):
        for bad in ({"text": "", "voice": "af_heart"}, {"text": "Hi.", "voice": "someone"}, {"text": "Hi."},
                    {"text": "Hi.", "voice": "af_heart", "lines": []}, {"text": "x" * 701, "voice": "af_heart"}):
            with self.subTest(bad):
                self.assertEqual(self.send("POST", "/runtime/speak", bad)[0], 400)
        self.assertEqual(self.send("POST", "/runtime/speak", {"text": "Hi.", "voice": "af_heart"},
                                   {"Origin": "https://example.com"})[0], 403)
        self.assertEqual(self.narrator.calls, [])


if __name__ == "__main__":
    unittest.main()
