"""Camera-independent gaze geometry and screen calibration.

The head pose comes from MediaPipe's canonical-face transformation, never
from the eye opening. Vertical iris displacement is normalized by eye WIDTH.
"""
import numpy as np
from scipy.interpolate import RBFInterpolator


def head_angles(matrix):
    rotation = np.asarray(matrix, dtype=float)[:3, :3]
    u, _, vt = np.linalg.svd(rotation)
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    yaw = np.arctan2(-rotation[2, 0], np.hypot(rotation[0, 0], rotation[1, 0]))
    pitch = np.arctan2(rotation[2, 1], rotation[2, 2])
    return np.degrees([yaw, pitch])


def angle_delta(current, neutral):
    return (np.asarray(current) - np.asarray(neutral) + 180) % 360 - 180


def eye_measurement(iris, a, b, top, bottom):
    axis = np.asarray(b) - a
    width = float(np.linalg.norm(axis))
    if width < 8:
        return None
    unit = axis / width
    if unit[0] < 0:
        unit = -unit
    vertical = np.array([-unit[1], unit[0]])
    opening = abs(float(np.dot(np.asarray(bottom) - top, vertical))) / width
    if opening < 0.075:
        return None  # Blink/closed eye: not evidence of looking away.
    hx = float(np.dot(np.asarray(iris) - a, axis)) / width**2
    vy = float(np.dot(np.asarray(iris) - (np.asarray(a) + b) / 2, vertical)) / width
    if not (-0.15 <= hx <= 1.15 and abs(vy) <= 0.45):
        return None
    return hx, vy


class ScreenModel:
    def __init__(self, features, targets, kind='poly'):
        features = np.asarray(features, dtype=float)
        self.center = np.median(features, axis=0)
        self.scale = np.maximum(np.std(features, axis=0), [0.02, 0.008, 8., 8.])
        self.kind = kind
        z = (features - self.center) / self.scale
        if kind == 'rbf':
            self.mapping = RBFInterpolator(z, targets, kernel='thin_plate_spline', smoothing=0.5)
        else:
            design = self.design(z)
            reg = np.eye(design.shape[1]) * 0.5
            reg[0, 0] = 0
            self.weights = np.linalg.solve(design.T @ design + reg, design.T @ targets)

    @staticmethod
    def design(z):
        x, y, yaw, pitch = np.asarray(z).T
        return np.column_stack([np.ones_like(x), x, y, x*x, y*y, x*y, yaw, pitch])

    def __call__(self, features):
        z = (np.asarray(features, dtype=float).reshape(1, 4) - self.center) / self.scale
        prediction = self.mapping(z) if self.kind == 'rbf' else self.design(z) @ self.weights
        return np.asarray(prediction[0])


def select_model(features, targets):
    """Leave one entire target out, not one frame from the same target."""
    features, targets = np.asarray(features), np.asarray(targets)
    best = None
    for kind in ('poly', 'rbf'):
        errors = []
        try:
            for i in range(len(features)):
                mask = np.arange(len(features)) != i
                model = ScreenModel(features[mask], targets[mask], kind)
                errors.append(np.linalg.norm(model(features[i]) - targets[i]))
            median, p90 = np.percentile(errors, [50, 90])
            print(f'{kind}: held-out target error median={median:.3f}, p90={p90:.3f}', flush=True)
            if np.isfinite(median) and median <= .18 and p90 <= .35:
                if best is None or median < best[0]:
                    best = (median, ScreenModel(features, targets, kind))
        except (ValueError, np.linalg.LinAlgError):
            continue
    return None if best is None else best[1]
