import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, test } from "vitest";
import App from "../src/App";
import type { Config } from "../src/api";
import Settings from "../src/pages/Settings";
import VehiclePage from "../src/pages/Vehicle";
import { ConfigContext, UserContext } from "../src/ui";
import { ADMIN, server, VEHICLE } from "./helpers";

const CONFIG: Config = { demo_login: null, timezone: "Asia/Kolkata", password_reset: false, demo: false, signup: false, needs_first_admin: false, admin_two_step: false, all_features: false };
const SETTINGS = {
  "GET /me/notifications": { available: { email: false, sms: false, whatsapp: false }, phone: null, level: "critical", email: false, sms: false, whatsapp: false, recent: [] },
  "GET /users": [ADMIN], "GET /branches": [], "GET /trackers/unlinked": { enabled: false, trackers: [] }, "GET /me/sessions": { here: "computer", other: null },
  "GET /fleet": { all_features: false, notice: "What is recorded", own_notice: false },
};
const summary = { distance_today_km: 0, trips_today: 0, open_alerts: 0, critical_alerts: 0, waiting: 0 };

test("the menu of the launch version has only what a fleet needs from the first day", async () => {
  server({ "GET /config": CONFIG, "GET /me": ADMIN, "GET /summary": summary, "GET /documents": [], "GET /vehicles": [] });
  render(<MemoryRouter initialEntries={["/documents"]}><App /></MemoryRouter>);
  await screen.findByRole("link", { name: "Live map" });
  const names = screen.getByRole("navigation", { name: "Main" }).querySelectorAll(".links a");
  expect([...names].map((a) => a.textContent)).toEqual(["Live map", "Vehicles", "Trips", "Alerts", "Approvals", "Drivers", "Documents", "Settings"]);
});

test("the vehicle page leaves out control and condition, and saving keeps the hidden values", async () => {
  const van = { ...VEHICLE, tyre_min_psi: 95, service_interval_km: 7777, tank_capacity: 60 };
  const calls = server({ [`GET /vehicles/7`]: van, "GET /drivers": [], "GET /branches": [], "PUT /vehicles/7": van });
  render(<MemoryRouter initialEntries={["/vehicles/7"]}><ConfigContext value={CONFIG}><UserContext value={ADMIN}><Routes><Route path="/vehicles/:id" element={<VehiclePage />} /></Routes></UserContext></ConfigContext></MemoryRouter>);
  await screen.findByRole("heading", { name: "Details" });
  for (const name of ["Remote control", "Tyre pressure", "Condition"]) expect(screen.queryByRole("heading", { name })).toBeNull();
  expect(calls.some((c) => c.path.includes("commands"))).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Edit" }));
  await userEvent.click(await screen.findByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")!.body).toMatchObject({ tyre_min_psi: 95, service_interval_km: 7777, tank_capacity: 60, any_hours: false }));
});

test("settings show where someone is signed in, and end the other session", async () => {
  let other: string | null = "phone";
  server({ ...SETTINGS, "GET /me/sessions": () => ({ body: { here: "computer", other } }), "DELETE /me/sessions/other": () => { other = null; return { status: 204 }; } });
  render(<MemoryRouter><ConfigContext value={CONFIG}><UserContext value={ADMIN}><Settings onUser={() => {}} /></UserContext></ConfigContext></MemoryRouter>);
  await userEvent.click(await screen.findByRole("button", { name: "Sign out the phone" }));
  await screen.findByText(/Only on this computer/);
  expect(screen.queryByRole("heading", { name: "Working hours" })).toBeNull();
});

test("the company writes its own notice for drivers", async () => {
  const calls = server({ ...SETTINGS, "PUT /fleet": () => ({ status: 204 }) });
  render(<MemoryRouter><ConfigContext value={CONFIG}><UserContext value={ADMIN}><Settings onUser={() => {}} /></UserContext></ConfigContext></MemoryRouter>);
  const box = await screen.findByLabelText("Text");
  await userEvent.clear(box);
  await userEvent.type(box, "Test Transport");
  await userEvent.click(screen.getByRole("button", { name: "Save the notice" }));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ notice: "Test Transport" }));
});
