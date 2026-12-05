"""Observable screen-gaze states. Missing data is NOT inattention."""
import math


class GazeState:
    def __init__(self, delay=3.0, debounce=.35, edge_error=(0., 0.)):
        self.delay, self.debounce = delay, debounce
        self.edge_error = tuple(max(0., float(v)) for v in edge_error)
        self.away_since = None
        self.counted = False
        self.events = 0
        self.last_time = None

    def update(self, now, gaze=None, reason=None):
        # A camera/inference stall cannot age an unseen look-away interval.
        if self.last_time is not None and now - self.last_time > .75:
            self.away_since, self.counted = None, False
        self.last_time = now
        if gaze is None or not all(math.isfinite(float(v)) for v in gaze):
            self.away_since, self.counted = None, False
            return 'TRACKING UNCERTAIN', reason or 'No reliable eye measurement', 'unknown'
        x, y = gaze
        if abs(x) > 3 or abs(y) > 3:
            self.away_since, self.counted = None, False
            return 'TRACKING UNCERTAIN', 'Outside calibrated range - press R', 'unknown'
        # Small overshoot allowance. This is a screen-relative coordinate,
        # not an iris threshold or a claim of cognitive concentration.
        # The return boundary must match the exit boundary. Previously a
        # top-edge estimate y=-.08 was accepted before a look-away but could
        # never end one (the return margin used to shrink to .05).
        margin = .10
        on_screen = -margin <= x <= 1 + margin and -margin <= y <= 1 + margin
        if on_screen:
            self.away_since, self.counted = None, False
            return 'LOOKING AT SCREEN', 'Estimated visual gaze on screen', 'screen'
        ex, ey = self.edge_error
        if -margin-ex <= x <= 1+margin+ex and -margin-ey <= y <= 1+margin+ey:
            self.away_since, self.counted = None, False
            return 'SCREEN EDGE - UNCERTAIN', 'Estimate overlaps screen edge within calibration error', 'unknown'
        if self.away_since is None:
            self.away_since = now
        duration = now - self.away_since
        if duration < self.debounce:
            return 'CHECKING GAZE', 'Brief movement - waiting for a stable signal', 'unknown'
        if duration >= self.delay:
            if not self.counted:
                self.events += 1
                self.counted = True
            return f'LOOKING AWAY ({duration:.1f}s)', 'Sustained estimated off-screen gaze', 'away'
        return 'LOOKING AWAY', f'Estimated off-screen gaze for {duration:.1f}s', 'brief'
