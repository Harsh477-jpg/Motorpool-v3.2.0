import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, test, vi } from "vitest";
import Fuel from "../src/pages/Fuel";
import Maintenance from "../src/pages/Maintenance";
import Settings from "../src/pages/Settings";
import VehiclePage from "../src/pages/Vehicle";
import VehicleForm from "../src/pages/VehicleForm";
import { today } from "../src/format";
import { UserContext } from "../src/ui";
import { ADMIN, server, show, VEHICLE } from "./helpers";

const RECORD = { id: 3, vehicle_id: 7, vehicle_name: "Van 1", plate: "KA 01 AB 1", type: "repair", description: "Clutch", service_date: "2026-12-01", odometer_km: 4800, cost: 2500, vendor: "City Motors" };
const BILL = { id: 9, vehicle_id: 7, vehicle_name: "Van 1", plate: "KA 01 AB 1", unit: "L", filled_on: "2026-12-02", quantity: 20, amount: 1800, odometer_km: 4900, full_tank: false, station: "Town", bill_no: "A1", approved: true, km_per_unit: null };

test("a maintenance record opens with what was saved, and only the change differs", async () => {
  const calls = server({ "GET /vehicles": [VEHICLE], "GET /maintenance": [RECORD], "PUT /maintenance/3": RECORD, "DELETE /maintenance/3": () => ({ status: 204 }) });
  show(<Maintenance />);
  await userEvent.click(await screen.findByRole("button", { name: /^Edit repair of Van 1/ }));
  const odometer = screen.getByLabelText(/^Odometer/);
  await userEvent.clear(odometer);
  await userEvent.type(odometer, "48000");
  expect(screen.getByText(/Please check: the vehicle is at 5,000 km now/)).toBeTruthy();
  await userEvent.clear(odometer);
  await userEvent.type(odometer, "4850");
  expect(screen.queryByText(/Please check/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")).toBeTruthy());
  const { id: _, vehicle_name: __, plate: ___, ...same } = RECORD;
  expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ ...same, odometer_km: 4850 });

  await userEvent.click(await screen.findByRole("button", { name: /^Delete repair of Van 1/ }));
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
});

test("adding after closing an edit starts with an empty form", async () => {
  server({ "GET /vehicles": [VEHICLE], "GET /maintenance": [RECORD] });
  show(<Maintenance />);
  await userEvent.click(await screen.findByRole("button", { name: /^Edit repair/ }));
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  await userEvent.click(screen.getByRole("button", { name: "Add record" }));
  expect(screen.getByLabelText<HTMLInputElement>("What was done").value).toBe("");
  expect(screen.getByLabelText<HTMLInputElement>("Date").value).toBe(today());
});

test("a fuel bill of a retired vehicle can be edited without moving it", async () => {
  const calls = server({ "GET /vehicles": [{ ...VEHICLE, id: 1, name: "Car" }], "GET /fuel": [BILL], "PUT /fuel/9": BILL });
  show(<Fuel />);
  await userEvent.click(await screen.findByRole("button", { name: /^Edit bill of Van 1/ }));
  await userEvent.clear(screen.getByLabelText("Amount, ₹"));
  await userEvent.type(screen.getByLabelText("Amount, ₹"), "1850");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ vehicle_id: 7, amount: 1850, full_tank: false, bill_no: "A1", odometer_km: 4900 }));
});

test("the odometer is corrected from the vehicle's page", async () => {
  const list = { "GET /vehicles/7": VEHICLE, "GET /documents?vehicle_id=7": [], "GET /vehicles/7/commands": [], "GET /alerts?vehicle_id=7&open_only=false&limit=6": [], [`GET /trips?vehicle_id=7&start=${today(-30)}&end=${today()}&limit=6`]: [] };
  const calls = server({ ...list, "PUT /vehicles/7/odometer": VEHICLE });
  render(<MemoryRouter initialEntries={["/vehicles/7"]}><UserContext value={ADMIN}><Routes><Route path="/vehicles/:id" element={<VehiclePage />} /></Routes></UserContext></MemoryRouter>);
  await userEvent.click(await screen.findByRole("button", { name: "Correct the odometer" }));
  const form = within(screen.getByRole("dialog"));
  await userEvent.clear(form.getByLabelText("Odometer, km"));
  await userEvent.type(form.getByLabelText("Odometer, km"), "6200");
  await userEvent.click(form.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ odometer_km: 6200, last_service_km: 0 }));
});

test("saving a vehicle keeps its own alert limits", async () => {
  const truck = { ...VEHICLE, tyre_min_psi: 90, battery_min_v: 23.6, any_hours: true };
  const calls = server({ "GET /drivers": [], "GET /branches": [], "PUT /vehicles/7": truck });
  const saved = vi.fn();
  show(<VehicleForm vehicle={truck} onClose={() => {}} onSaved={saved} />);
  await userEvent.click(await screen.findByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saved).toHaveBeenCalled());
  expect(calls.at(-1)!.body).toMatchObject({ tyre_min_psi: 90, energy_min_pct: 15, battery_min_v: 23.6, coolant_max_c: 112, any_hours: true });
});

const SETTINGS = { "GET /me/notifications": { available: {}, phone: null, level: "critical", recent: [] }, "GET /working-hours": { enabled: false, days: [0, 1], start: "08:00:00", end: "20:00:00" } };

test("working hours are saved with the days that are ticked", async () => {
  const calls = server({ ...SETTINGS, "PUT /working-hours": {} });
  show(<Settings onUser={() => {}} />, { ...ADMIN, role: "manager" });
  await userEvent.click(await screen.findByLabelText(/Alert when a vehicle is driven/));
  await userEvent.click(screen.getByLabelText("Sat"));
  await userEvent.click(within(screen.getByText("Working hours").closest("section")!).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ enabled: true, days: [0, 1, 5], start: "08:00", end: "20:00" }));
});

test("a branch manager is not shown the hours of the whole fleet", async () => {
  server(SETTINGS);
  show(<Settings onUser={() => {}} />, { ...ADMIN, role: "manager", branch_id: 2 });
  await screen.findByText("Alerts sent to you");
  expect(screen.queryByText("Working hours")).toBeNull();
});
