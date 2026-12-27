"""Stands in for real trackers. It talks to the API the same way a tracker would.

Run with: python -m app.simulator
"""

import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from .config import get_settings
from .db import SessionLocal, engine
from .driving import Drive
from .models import Vehicle
from .roads import get_roads
from .security import device_key
from .seed import FLEET

log = logging.getLogger("simulator")
settings = get_settings()
STYLE = {f"SIM-{i:04d}": (row[6], row[7]) for i, row in enumerate(FLEET, 1)}


class SimVehicle:
    def __init__(self, v: Vehicle):
        self.rng = random.Random()
        self.roads = get_roads()
        self.id, self.electric = v.id, v.fuel_type == "electric"
        self.pace, self.roughness = STYLE.get(v.device_id, (1.0, 0.3))
        s = v.state
        self.node = self.roads.nearest(s.lat, s.lng) if s.lat is not None else self.rng.randrange(len(self.roads.nodes))
        self.lat, self.lng = self.roads.nodes[self.node]
        self.heading, self.speed, self.ignition = s.heading, 0.0, False
        self.locked = True if s.locked is None else s.locked
        self.climate_on, self.target_temp = False, 24.0
        self.cabin_temp = s.climate_temp_c or 28.0
        self.odometer = s.odometer_km
        self.energy = s.energy_pct if s.energy_pct is not None else 70.0
        self.battery = s.battery_v or 12.6
        self.coolant = s.coolant_c or 32.0
        self.tyres = [p or 33.0 for p in (s.tyre_fl_psi, s.tyre_fr_psi, s.tyre_rl_psi, s.tyre_rr_psi)]
        self.fault = s.fault_code
        self.drive: Drive | None = None
        self.destination = self.node
        self.engine_off_in = 0.0
        # Most vehicles set off within seconds; the rest start parked so every state is visible.
        self.parked_for = self.rng.uniform(0, 8) if self.rng.random() < 0.7 else self.rng.uniform(60, 240)
        self.refresh(v)

    def refresh(self, v: Vehicle) -> None:
        self.headers = {"X-Device-Id": v.device_id, "X-Device-Key": device_key(v)}
        self.can_drive = v.status == "active"

    def advance(self, seconds: int) -> None:
        for _ in range(seconds):
            self._second()

    def _second(self) -> None:
        if self.drive:
            metres = self.drive.step()
            self.lat, self.lng, self.heading, self.speed = self.drive.lat, self.drive.lng, self.drive.heading, self.drive.speed
            self.odometer += metres / 1000
            self.energy = max(1.0, self.energy - metres / 1000 * (0.32 if self.electric else 0.18))
            if self.drive.done:
                self.node = self.destination
                self._park(self.rng.uniform(60, 300))
        elif self.ignition:  # started remotely, standing still
            self.engine_off_in -= 1
            if self.engine_off_in <= 0:
                self._park(self.rng.uniform(60, 300))
        else:
            self.parked_for -= 1
            if self.energy < 12:
                self.energy = 95.0  # refuelled or recharged while parked
            if self.parked_for <= 0 and self.can_drive:
                self._depart()
        warm = (62 if self.electric else 90) if self.ignition else 32
        self.coolant += (warm - self.coolant) * (0.01 if self.ignition else 0.002)
        self.cabin_temp += ((self.target_temp if self.climate_on else 29) - self.cabin_temp) * 0.01

    def _depart(self) -> None:
        self.destination, path = self.roads.random_trip(self.rng, self.node)
        self.drive = Drive(path, self.rng, self.pace, self.roughness)
        self.ignition = self.locked = self.climate_on = True

    def _park(self, seconds: float) -> None:
        self.drive, self.speed, self.ignition, self.climate_on, self.locked = None, 0.0, False, False, True
        self.parked_for = seconds

    def execute(self, type_: str, params: dict) -> tuple[bool, str]:
        moving = self.speed > 1
        if type_ in ("unlock", "engine_start", "engine_stop") and moving:
            return False, "Refused: the vehicle is moving"
        if type_ == "lock":
            self.locked = True
            return True, "Doors locked"
        if type_ == "unlock":
            self.locked = False
            self.parked_for = max(self.parked_for, 120)
            return True, "Doors unlocked"
        if type_ == "engine_start":
            if not self.ignition:
                self.ignition, self.engine_off_in = True, 600
            return True, "Engine running, stops by itself after 10 minutes"
        if type_ == "engine_stop":
            if self.drive:
                self.node = self.roads.nearest(self.lat, self.lng)
            self._park(300)
            return True, "Engine stopped"
        if type_ == "climate_on":
            self.climate_on, self.target_temp = True, params.get("temp_c", 22)
            if not self.ignition:
                self.ignition, self.engine_off_in = True, 600
            return True, f"Climate set to {self.target_temp:g} °C"
        if type_ == "climate_off":
            self.climate_on = False
            return True, "Climate off"
        if type_ == "horn_lights":
            return True, "Horn and lights activated"
        return False, f"This tracker does not support {type_}"

    def reading(self) -> dict:
        jitter = self.rng.uniform(-0.05, 0.05)
        return {
            "lat": round(self.lat, 6), "lng": round(self.lng, 6), "speed_kmh": round(self.speed, 1), "heading": round(self.heading, 1), "ignition": self.ignition,
            "locked": self.locked, "climate_on": self.climate_on, "climate_temp_c": round(self.cabin_temp, 1), "odometer_km": round(self.odometer, 3),
            "energy_pct": round(self.energy, 2), "battery_v": round((13.9 if self.ignition and not self.electric and self.battery > 11.8 else self.battery) + jitter, 2),
            "coolant_c": round(self.coolant, 1), "fault_code": self.fault, **{k: round(p, 1) for k, p in zip(("tyre_fl_psi", "tyre_fr_psi", "tyre_rl_psi", "tyre_rr_psi"), self.tyres)},
        }

    def report(self, client: httpx.Client) -> None:
        reply = client.post("/api/device/telemetry", json=self.reading(), headers=self.headers)
        reply.raise_for_status()
        for command in reply.json()["commands"]:
            ok, detail = self.execute(command["type"], command["params"])
            # Send the new state first, so the dashboard shows it as soon as the command reads as done.
            client.post("/api/device/telemetry", json=self.reading(), headers=self.headers).raise_for_status()
            client.post(f"/api/device/commands/{command['id']}/result", json={"ok": ok, "detail": detail}, headers=self.headers).raise_for_status()


def load(fleet: dict[int, SimVehicle]) -> dict[int, SimVehicle]:
    """Picks up vehicles added, edited or retired since the last look, keeping the rest as they are."""
    with SessionLocal() as db:
        rows = db.scalars(select(Vehicle).options(joinedload(Vehicle.state)).where(Vehicle.simulated, Vehicle.status != "retired")).all()
    out = {}
    for v in rows:
        if v.id in fleet:
            fleet[v.id].refresh(v)
        out[v.id] = fleet.get(v.id) or SimVehicle(v)
    return out


def main() -> None:
    if not settings.demo_data:
        raise SystemExit("Made-up vehicles only exist in the demo. Set DEMO_DATA=true to try it.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    fleet: dict[int, SimVehicle] = {}
    last_load, healthy = 0.0, None
    # trust_env=False: the API is local, so never go through a system proxy.
    with httpx.Client(base_url=settings.api_url, timeout=15, trust_env=False) as client, ThreadPoolExecutor(8) as pool:
        while True:
            began = time.monotonic()

            def tick(sim: SimVehicle) -> None:
                sim.advance(max(1, round(settings.sim_interval_seconds)))
                sim.report(client)

            try:
                client.get("/api/health").raise_for_status()
                if began - last_load > 15:
                    fleet, last_load = load(fleet), began
                errors = [e for e in pool.map(lambda s: _attempt(tick, s), fleet.values()) if e]
                if errors:
                    log.warning("%d of %d vehicles failed to report: %s", len(errors), len(fleet), errors[0])
                if healthy is not True:
                    log.info("Reporting for %d simulated vehicles", len(fleet))
                healthy = True
            except (httpx.HTTPError, SQLAlchemyError) as e:
                if healthy is not False:
                    log.info("Waiting for the API at %s (%s)", settings.api_url, type(e).__name__)
                healthy = False
                engine.dispose()
            time.sleep(max(0.2, settings.sim_interval_seconds - (time.monotonic() - began)))


def _attempt(fn, arg) -> Exception | None:
    try:
        fn(arg)
    except httpx.HTTPError as e:
        return e
    return None


if __name__ == "__main__":
    main()
