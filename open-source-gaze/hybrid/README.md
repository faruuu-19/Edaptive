# Experimental glasses-routed gaze preview

Run `../../run.ps1` from this directory, or use `run.ps1` from the repository root.

Requested routing:

- Glasses/eyewear detected: existing SchoolOS MediaPipe iris/head tracker.
- No glasses detected: original authors full-face pretrained-model adapter.

The user confirmed that the earlier method means the MediaPipe tracker.
Both branches use their own newly fitted, validated screen mapping. Their
calibration weights are not shared, and a route/mode change invalidates the
active calibration. A new calibration is required before screen labels resume.

## Detection and controls

A dedicated pretrained FrameFind binary glasses/no-glasses ONNX classifier runs locally on the eye-and-brow region. Its published preprocessing uses a 112x112 RGB crop with ImageNet normalization; its single output logit is converted with sigmoid. No classifier training was performed here.

Automatic routing requires score >= 0.80 for eyewear or <= 0.20 for no eyewear,
at least three samples and 1.5 seconds of continuous evidence. After a route
has been confirmed, ambiguous scores retain it for at most two seconds since
the last strong supporting reading. Sustained ambiguity or missing detection
pauses gaze output. Strong contradictory readings pause immediately and cannot
use this grace period. A single contradictory reading cannot
switch trackers. Profile/head-turned views keep the last confirmed route
rather than attempting to reclassify partially hidden frames.

- A: automatic detection.
- G: manually force the glasses/MediaPipe route.
- N: manually force the no-glasses/authors route.
- Space or R: load/calibrate the selected tracker; follow the calibration
  window's readiness and target instructions.
- Q or Escape: quit the main screen. Q quits during calibration.

The preview is fullscreen. Only one component owns the webcam. The MediaPipe
branch directly calls the deployed `Tracker.read` feature code with replayed
frames and shared landmarks; no second camera connection is opened. The
authors model loads only when its route is calibrated, which may take time.

## What has and has not been tested

Thirteen software tests cover preprocessing, binary-logit interpretation,
stable routing, missing/uncertain scores, profile views, manual overrides,
camera gaps and calibration-generation invalidation.

Three image smoke checks are recorded in binary_classifier_smoke.json: the two supplied glasses screenshots scored 0.9874 and 0.9982, and a no-glasses sample scored 0.0162. All three match their labels. These examples are not an accuracy benchmark or a gaze evaluation.

This router does NOT establish that MediaPipe works better with glasses. Its
earlier fixed 16-image offline pilot rejected all 15 participant-day mappings;
see the repository-root README for limitations. The authors
branch also remains an adapted live pipeline with estimated camera intrinsics
and MediaPipe landmarks instead of original OpenFace. Each branch still must
pass personal calibration and independent checks, followed by a labelled live
on/off-screen trial. Do not report improved gaze accuracy from routing alone.

No camera video/images are recorded or uploaded by the hybrid preview. It
logs route changes and accepted-calibration summaries under `sessions/`.

## Detector provenance

Pretrained classifier: https://github.com/moraxh/FrameFind
Weights: https://raw.githubusercontent.com/moraxh/FrameFind/main/models/glasses/v1/glasses.onnx
License: MIT, copyright 2026 Jorge Mora. The downloaded license and SHA-256 provenance manifest are weights/BINARY_GLASSES_LICENSE.txt and weights/binary_manifest.json. The older general face-attribute weights are retained but are not used.

The authors' gaze checkpoint/source retains its original CC BY-NC-SA 4.0
terms and citation recorded in `../../gaze-evaluation/sources.json`.

