"""Local webcam gaze tracker with visible, independently checked calibration."""
import os
import time
from pathlib import Path
from dataclasses import dataclass
from collections import deque

import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from gaze_math import eye_measurement, head_angles, select_model


class CalibrationAborted(Exception):
    pass


def screen_size():
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
        return ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
    except Exception:
        return 1280, 720


SW, SH = screen_size()


class Tracker:
    def __init__(self):
        self.status = 'Starting camera'
        self.pose = None
        self.iris_pixels = []
        self.frame = None
        index = int(os.environ.get('ATTENTION_CAMERA', '0'))
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_ANY)
        if not self.cap.isOpened():
            raise RuntimeError(f'Cannot open camera {index}. Close other camera apps. Set ATTENTION_CAMERA if needed.')
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        try:
            self.landmarker = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                base_options=python.BaseOptions(model_asset_path=str(Path(__file__).with_name('face_landmarker.task'))),
                running_mode=vision.RunningMode.VIDEO, num_faces=1,
                output_facial_transformation_matrixes=True))
        except Exception:
            self.cap.release()
            raise
        self.timestamp = 0

    def read(self):
        self.pose, self.iris_pixels = None, []
        ok, frame = self.cap.read()
        if not ok:
            self.status = 'Camera frame unavailable'
            self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
            return self.frame, None
        frame = cv2.flip(frame, 1)
        self.frame = frame
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self.timestamp = max(self.timestamp + 1, time.monotonic_ns() // 1_000_000)
        result = self.landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), self.timestamp)
        if not result.face_landmarks:
            self.status = 'No face detected - face the camera'
            return frame, None
        if not result.facial_transformation_matrixes:
            self.status = 'Head pose unavailable'
            return frame, None
        self.pose = head_angles(result.facial_transformation_matrixes[0])
        lm = result.face_landmarks[0]
        h, w = frame.shape[:2]
        def p(i):
            return np.array([lm[i].x*w, lm[i].y*h])
        left = eye_measurement(p(468), p(33), p(133), p(159), p(145))
        right = eye_measurement(p(473), p(362), p(263), p(386), p(374))
        self.iris_pixels = [p(468).astype(int), p(473).astype(int)]
        if left is None or right is None:
            self.status = 'Eyes closed / eye landmarks uncertain'
            return frame, None
        eye = (np.asarray(left) + np.asarray(right)) / 2
        features = np.r_[eye, self.pose]
        if not np.all(np.isfinite(features)):
            self.status = 'Invalid eye measurement'
            return frame, None
        self.status = 'Face and eyes detected'
        return frame, features

    def close(self):
        self.cap.release()
        self.landmarker.close()


def text(canvas, message, point, scale=.7, color=(235, 235, 235)):
    cv2.putText(canvas, message, point, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2, cv2.LINE_AA)


def key(win):
    k = cv2.waitKey(1) & 255
    if k == ord('q') or cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
        raise CalibrationAborted()
    return k


def calibration_canvas(tracker, title, detail, target=None, collecting=False):
    canvas = np.full((SH, SW, 3), 24, dtype=np.uint8)
    text(canvas, title, (30, 110), .8)
    text(canvas, detail, (30, 145), .6)
    color = (70, 220, 90) if collecting else (60, 180, 255)
    if target is not None:
        x, y = (np.asarray(target) * [SW, SH]).astype(int)
        cv2.circle(canvas, (x, y), 20, color, 2, cv2.LINE_AA)
        cv2.circle(canvas, (x, y), 5, (255, 255, 255), -1)
    # Keep the preview away from edge targets. It exposes a covered/frozen camera.
    pw, ph = min(240, SW//4), min(180, SH//4)
    if tracker.frame is not None:
        preview = cv2.resize(tracker.frame, (pw, ph))
        canvas[SH-ph-50:SH-50, SW//2-pw//2:SW//2-pw//2+pw] = preview
    text(canvas, tracker.status, (30, SH-20), .6, color)
    return canvas


@dataclass
class Calibration:
    model: object
    neutral: np.ndarray
    median_error: float
    p90_error: float
    kind: str
    edge_error: tuple = (0., 0.)

    def __call__(self, features):
        return self.model(features)


def calibrate(tracker):
    win = 'calibration'
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.setWindowProperty(win, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

    def collect(target, title, seconds=1.2):
        started = time.monotonic()
        samples = []
        good_time = 0.
        last = started
        while time.monotonic() - started < 8:
            _, f = tracker.read()
            now = time.monotonic()
            dt, last = min(now-last, .1), now
            sampling = now-started >= .7 and f is not None
            if sampling:
                samples.append(f)
                good_time += dt
            canvas = calibration_canvas(tracker, title,
                f'Look at the dot; keep your head comfortable and still. {min(good_time/seconds,1):.0%}  | Q: quit',
                target, sampling)
            cv2.imshow(win, canvas)
            key(win)
            if good_time >= seconds and len(samples) >= 8:
                return np.median(samples, axis=0)
        return None

    def retry(message):
        while True:
            tracker.read()
            canvas = calibration_canvas(tracker, 'Calibration needs another try', message + ' | R: retry  Q: quit')
            cv2.imshow(win, canvas)
            if key(win) == ord('r'):
                return

    try:
        while True:
            # No countdown until the person is ready and the eyes are visible.
            ready_since = None
            while True:
                _, f = tracker.read()
                if f is None:
                    ready_since = None
                elif ready_since is None:
                    ready_since = time.monotonic()
                ready = ready_since is not None and time.monotonic()-ready_since >= .5
                canvas = calibration_canvas(tracker, 'Gaze calibration - get ready',
                    'SPACE: start when your face and eyes are visible | Q: quit', [.5,.5], ready)
                cv2.imshow(win, canvas)
                if key(win) == ord(' ') and ready:
                    break
            center = collect([.5, .5], 'Neutral head position')
            if center is None:
                retry('Could not detect open eyes consistently.')
                continue
            coords = [.06, .3533, .6467, .94]
            targets = np.array([(x,y) for y in coords for x in coords])
            features = []
            for i, target in enumerate(targets):
                f = collect(target, f'Calibration target {i+1}/16')
                if f is None:
                    break
                features.append(f)
            if len(features) != 16:
                retry('A target had too few valid eye measurements.')
                continue
            model = select_model(features, targets)
            if model is None:
                retry('Screen mapping was inconsistent. Follow dots with your eyes, not your head.')
                continue
            # These locations are not used to fit or select the model.
            # Explicit edge checks catch the reported top-of-screen failure.
            checks = [[.5,.03], [.03,.5], [.97,.5], [.5,.97], [.5,.5]]
            errors, residuals = [], []
            for i, target in enumerate(checks):
                f = collect(target, f'Independent validation {i+1}/5', seconds=.8)
                if f is None:
                    break
                prediction = model(f)
                residuals.append(np.abs(prediction - target))
                errors.append(float(np.linalg.norm(prediction - target)))
            median, p90 = np.percentile(errors, [50,90]) if len(errors) == 5 else (float('inf'),float('inf'))
            print(f'Independent calibration check: median={median:.3f}, p90={p90:.3f} screen units', flush=True)
            if not np.isfinite(median) or median > .18 or p90 > .30:
                retry(f'Validation error too high ({median:.0%}). Adjust lighting/reflections and retry.')
                continue
            print('Calibration accepted; entering live screen-gaze monitoring.', flush=True)
            # Empirical per-axis error band, not a confidence interval or
            # accuracy guarantee. Borderline predictions stay uncertain.
            edge_error = tuple(np.percentile(residuals, 90, axis=0))
            return Calibration(model, center[2:], median, p90, model.kind, edge_error)
    finally:
        cv2.destroyWindow(win)


if __name__ == '__main__':
    from attention import run
    run()
