import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import type { User, Vehicle } from "../src/api";
import { UserContext } from "../src/ui";

export const ADMIN: User = { id: 1, name: "Asha", email: "asha@example.com", role: "admin", active: true, branch_id: null, two_step: false, invited: false, approved: true, email_verified_at: "2026-12-01T00:00:00Z" };

type Reply = { status?: number; body?: unknown };
export type Call = { method: string; path: string; body: unknown };

/** Answers requests from a table of "METHOD /path" and records what was sent. Unknown requests fail the test. */
export function server(replies: Record<string, unknown | ((body: any) => Reply)>) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET", path = url.replace("/api", "");
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
    calls.push({ method, path, body });
    const reply = replies[`${method} ${path}`];
    if (reply === undefined) throw new Error(`No reply for ${method} ${path}`);
    const { status = 200, body: out } = typeof reply === "function" ? reply(body) : { body: reply };
    return new Response(status === 204 ? null : JSON.stringify(out), { status });
  });
  return calls;
}

export const show = (page: ReactNode, user: User = ADMIN) => render(<MemoryRouter><UserContext value={user}>{page}</UserContext></MemoryRouter>);

export const VEHICLE: Vehicle = {
  id: 7, name: "Van 1", plate: "KA 01 AB 1", vin: null, make: "Tata", model: "Ace", year: 2023, fuel_type: "diesel", status: "active", driver_id: 4, driver: null,
  speed_limit_kmh: 80, service_interval_km: 10000, last_service_km: 0, last_service_date: null, insurance_expiry: null, tyre_min_psi: 26, energy_min_pct: 15, battery_min_v: 11.8, coolant_max_c: 112, any_hours: false, tank_capacity: null, approved: true, simulated: false, branch_id: 2, tracker_uid: "860000000000001", phone: false,
  commands: ["engine_stop", "engine_start"], activity: "parked", service_due_in_km: 5000,
  state: {
    last_seen: new Date().toISOString(), lat: null, lng: null, speed_kmh: 0, heading: 0, ignition: false, locked: null, climate_on: null, climate_temp_c: null, odometer_km: 5000,
    energy_pct: null, battery_v: null, coolant_c: null, tyre_fl_psi: null, tyre_fr_psi: null, tyre_rl_psi: null, tyre_rr_psi: null, fault_code: null,
  },
};
