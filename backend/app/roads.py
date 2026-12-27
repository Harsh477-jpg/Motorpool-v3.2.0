"""A small road network (central and east Bengaluru) so demo vehicles drive on real streets.

Data: © OpenStreetMap contributors, via Overture Maps Foundation, under the ODbL.
"""

import heapq
import json
import random
from functools import lru_cache
from pathlib import Path

from .telemetry import distance_m

DATA = Path(__file__).parent / "data" / "roads.json"


class Roads:
    def __init__(self):
        raw = json.loads(DATA.read_text(encoding="utf-8"))
        self.nodes: list[tuple[float, float]] = [tuple(n) for n in raw["nodes"]]
        self.out: list[list] = [[] for _ in self.nodes]
        for a, b, cls, _name, flat in raw["edges"]:
            pts = [self.nodes[a], *zip(flat[::2], flat[1::2]), self.nodes[b]]
            length = sum(distance_m(*p, *q) for p, q in zip(pts, pts[1:]))
            speed = raw["speeds_kmh"][cls]
            self.out[a].append((b, length / speed, speed, pts))

    def nearest(self, lat: float, lng: float) -> int:
        return min(range(len(self.nodes)), key=lambda i: (self.nodes[i][0] - lat) ** 2 + (self.nodes[i][1] - lng) ** 2)

    def route(self, start: int, end: int) -> list[tuple[float, float, float]]:
        """Fastest path as (lat, lng, road speed). Every node can reach every other node."""
        best, back, heap = {start: 0.0}, {}, [(0.0, start)]
        while heap:
            cost, node = heapq.heappop(heap)
            if node == end:
                break
            if cost > best[node]:
                continue
            for edge in self.out[node]:
                total = cost + edge[1]
                if total < best.get(edge[0], float("inf")):
                    best[edge[0]], back[edge[0]] = total, (node, edge)
                    heapq.heappush(heap, (total, edge[0]))
        legs, node = [], end
        while node != start:
            node, edge = back[node]
            legs.append(edge)
        path = []
        for _, _, speed, pts in reversed(legs):
            path.extend((lat, lng, speed) for lat, lng in pts[0 if not path else 1 :])
        return path

    def random_trip(self, rng: random.Random, start: int, min_km: float = 2.5, max_km: float = 10) -> tuple[int, list]:
        a = self.nodes[start]
        while True:
            end = rng.randrange(len(self.nodes))
            if min_km * 1000 <= distance_m(*a, *self.nodes[end]) <= max_km * 1000:
                return end, self.route(start, end)


@lru_cache
def get_roads() -> Roads:
    return Roads()
