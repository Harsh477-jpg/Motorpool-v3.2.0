"""Moves a simulated vehicle along a route, one second at a time."""

import math
import random

from .telemetry import distance_m


def bearing(lat1, lng1, lat2, lng2) -> float:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lng2 - lng1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360


class Drive:
    def __init__(self, path: list[tuple[float, float, float]], rng: random.Random, pace: float = 1.0, roughness: float = 0.1):
        self.path, self.rng, self.pace, self.roughness = path, rng, pace, roughness
        self.i, self.offset, self.speed, self.heading = 0, 0.0, 0.0, 0.0
        self.lat, self.lng = path[0][:2]
        self.lengths = [distance_m(*a[:2], *b[:2]) for a, b in zip(path, path[1:])]
        self.remaining = sum(self.lengths)
        self.wait = 0.0
        self.next_stop = rng.uniform(300, 1200)  # metres until the next red light
        self.harsh_for, self.harsh_target = 0, 0.0

    @property
    def done(self) -> bool:
        return self.i >= len(self.lengths)

    def step(self) -> float:
        """Advances one second. Returns metres travelled."""
        if self.done:
            self.speed = 0.0
            return 0.0
        if self.wait > 0:
            self.wait -= 1
            self.speed = 0.0
            return 0.0
        target = self.path[self.i][2] * self.pace
        gap = min(self.remaining, self.next_stop)
        # Slow down so that a comfortable brake reaches walking pace at the stop.
        target = min(target, max(7.0, 3.6 * math.sqrt(2 * 1.3 * max(gap - 5, 0))))
        speed_up, slow_down = 6.0, 7.0  # km/h per second
        if self.harsh_for == 0 and self.rng.random() < self.roughness / 200:
            # A short burst: stamp on the brakes when moving, or floor it when slow.
            self.harsh_for, self.harsh_target = 4, 5.0 if self.speed > 38 else target
        if self.harsh_for > 0:
            self.harsh_for -= 1
            target, speed_up, slow_down = min(target, self.harsh_target), 14.0, 16.0
        if target > self.speed:
            self.speed = min(target, self.speed + speed_up)
        else:
            self.speed = max(target, self.speed - slow_down)
        metres = min(self.speed / 3.6, self.remaining)
        self.remaining -= metres
        self.next_stop -= metres
        if self.next_stop <= 0 and self.remaining > 200:
            self.wait = self.rng.uniform(5, 40)
            self.next_stop = self.rng.uniform(300, 1500)
        self._advance(metres)
        return metres

    def _advance(self, metres: float) -> None:
        self.offset += metres
        while not self.done and self.offset >= self.lengths[self.i] - 1e-6:
            self.offset -= self.lengths[self.i]
            self.i += 1
        if self.done or self.remaining <= 1e-6:
            self.i, self.speed = len(self.lengths), 0.0
            self.lat, self.lng = self.path[-1][:2]
            return
        (lat1, lng1, _), (lat2, lng2, _) = self.path[self.i], self.path[self.i + 1]
        f = max(0.0, self.offset) / self.lengths[self.i]
        self.lat, self.lng = lat1 + f * (lat2 - lat1), lng1 + f * (lng2 - lng1)
        self.heading = bearing(lat1, lng1, lat2, lng2)
