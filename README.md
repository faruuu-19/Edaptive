# Hybrid gaze monitoring

A local Windows webcam prototype that automatically selects between two gaze estimators using a pretrained binary glasses classifier. Project credit: [@amnacpp](https://github.com/amnacpp).

## How it works

1. MediaPipe locates the face and eye region from one webcam stream.
2. The already-trained [FrameFind](https://github.com/moraxh/FrameFind) ONNX classifier predicts glasses/no glasses from a 112x112 eye-and-brow crop. No classifier training is performed here.
3. Glasses select our MediaPipe iris/head-pose tracker. No glasses select the pretrained full-face gaze model from Zhang et al., CVPR Workshops 2017.
4. Each route fits its own personal screen calibration and performs independent validation before reporting gaze. Switching routes invalidates that calibration.
5. Calibrated gaze coordinates and temporal logic produce on-screen, looking-away, or uncertain output. Missing faces and uncertain measurements pause output.

Automatic routing requires at least three consistent samples over 1.5 seconds, with classifier scores >=0.80 for glasses or <=0.20 for no glasses. Brief ambiguous readings have a two-second grace period after confirmation; strong opposing readings pause output immediately. Head-turned views retain the previously confirmed route.

## Setup and run

Use Windows, Python 3.11, a webcam, and an internet connection for installation. Close other camera applications. From this folder in PowerShell:

```powershell
.\setup.ps1
.\run.ps1
```

Setup creates a local virtual environment and downloads the large original authors checkpoint from its publisher, verifying its SHA-256 against the exact checkpoint tested here. The smaller binary glasses model and MediaPipe landmark asset are included. No dataset download is needed to run live.

The application opens fullscreen. Wait for glasses detection to settle, then press **Space** and follow the calibration targets. Keep the laptop and seating position steady. Recalibrate after moving the device or significantly changing position.

| Key | Action |
| --- | --- |
| A | Automatic glasses detection |
| G | Force glasses / MediaPipe |
| N | Force no glasses / authors model |
| Space or R | Calibrate selected route |
| Q or Escape | Quit preview |

## Validation and limitations

Run the software checks:

```powershell
.\.venv\Scripts\python.exe -B .\open-source-gaze\hybrid\test_hybrid.py
```

Thirteen tests check preprocessing, binary-logit conversion, route stability, uncertainty, missing frames, manual overrides, and calibration invalidation. Three image smoke checks correctly classified two supplied glasses screenshots (scores 0.9874 and 0.9982) and one no-glasses image (0.0162). These are software checks and examples, not a population accuracy study.

The user reported that the current live prototype worked in their trial. This does not establish accuracy across users, glasses, reflections, or lighting. Routing by glasses is a project design choice; it does not prove MediaPipe performs better with glasses. An earlier fixed-image MediaPipe pilot rejected all 15 participant-day calibrations under that pilot's protocol. That offline result is not an evaluation of this complete live routing system.

The authors route is an adapter: it uses the original released weights and normalization, but replaces OpenFace with MediaPipe landmarks and estimates camera intrinsics. It is not an untouched reproduction. Neither route measures cognitive attention directly; gaze is only a proxy. Failed calibration should be retried after adjusting reflections or seating, rather than bypassed.

Camera images/video are neither recorded nor uploaded by this application. Local route-change and calibration-summary logs are written under `open-source-gaze/hybrid/sessions/` and excluded from Git.

## Credits and licenses

- Project credit: [@amnacpp](https://github.com/amnacpp).
- Glasses classifier: [FrameFind by Jorge Mora](https://github.com/moraxh/FrameFind), MIT. Included license and checksum are under `open-source-gaze/hybrid/weights/`.
- Gaze model: Zhang, Sugano, Fritz, Bulling, *It's Written All Over Your Face: Full-Face Appearance-Based Gaze Estimation*, CVPRW 2017, [DOI](https://doi.org/10.1109/CVPRW.2017.284). Original [code/model source](https://www.collaborative-ai.org/research/datasets/MPIIFaceGaze/) uses CC BY-NC-SA 4.0 terms. This is a research/noncommercial prototype; preserve the upstream attribution and terms.
- [MediaPipe](https://github.com/google-ai-edge/mediapipe) supplies face/iris landmarks. Its upstream code is Apache-2.0; retain upstream asset terms for the landmark model.

The large authors model, private captures, local session logs, environments, unrelated curriculum content, and dataset archives are excluded from this branch.
