import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import ImportFile from "../src/ImportFile";
import { today } from "../src/format";
import Alerts from "../src/pages/Alerts";
import Documents from "../src/pages/Documents";
import Fuel from "../src/pages/Fuel";
import Settings from "../src/pages/Settings";
import VehicleForm from "../src/pages/VehicleForm";
import { ADMIN, server, show, VEHICLE } from "./helpers";

test("saving a vehicle keeps its branch, driver and tracker", async () => {
  const calls = server({ "GET /drivers": [{ id: 4, name: "Ravi", active: true, approved: true }], "GET /branches": [{ id: 2, name: "Depot" }], "PUT /vehicles/7": () => ({ body: VEHICLE }) });
  const saved = vi.fn();
  show(<VehicleForm vehicle={VEHICLE} onClose={() => {}} onSaved={saved} />);
  await screen.findByLabelText("Branch");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saved).toHaveBeenCalled());
  expect(calls.at(-1)!.body).toMatchObject({ branch_id: 2, driver_id: 4, tracker_uid: "860000000000001", plate: "KA 01 AB 1" });
});

test("an import with a bad row cannot be saved, and a good one can", async () => {
  let problems = [{ row: 3, problem: "No branch called 'X'" }];
  const calls = server({
    "POST /import/drivers?save=false": () => ({ body: { rows: 2, saved: 0, problems } }),
    "POST /import/drivers?save=true": () => ({ body: { rows: 2, saved: 2, problems: [] } }),
  });
  const done = vi.fn();
  show(<ImportFile kind="drivers" onClose={() => {}} onDone={done} />);
  const file = new File(["name\nA\nB"], "drivers.csv");
  await userEvent.upload(screen.getByLabelText("File to import"), file);
  expect(await screen.findByText("No branch called 'X'")).toBeTruthy();
  const save = screen.getByRole<HTMLButtonElement>("button", { name: "Import" });
  expect(save.disabled).toBe(true);
  problems = [];
  await userEvent.upload(screen.getByLabelText("File to import"), file);
  await screen.findByText("All 2 rows look good.");
  await userEvent.click(save);
  await screen.findByText("Added 2 drivers.");
  expect(done).toHaveBeenCalledOnce();
  expect(await (calls.at(-1)!.body as Blob).text()).toBe("name\nA\nB");
});

test("documents show what has expired and what is close", async () => {
  const doc = (id: number, expires_on: string) => ({ id, vehicle_id: 7, vehicle_name: "Van 1", plate: "P", type: "puc", number: null, notes: null, expires_on });
  server({ "GET /documents": [doc(1, today(-1)), doc(2, today(10)), doc(3, today(200))], "GET /vehicles": [VEHICLE] });
  show(<Documents />);
  await screen.findByText(/^Expired/);
  expect(screen.getByText(/^Expires/)).toBeTruthy();
  expect(screen.getAllByRole("row")).toHaveLength(4);
  await userEvent.click(screen.getByLabelText(/Only expired/));
  expect(screen.getAllByRole("row")).toHaveLength(3);
});

test("a viewer sees fuel bills but cannot change them", async () => {
  const bill = { id: 1, vehicle_id: 7, vehicle_name: "Van 1", plate: "P", unit: "L", filled_on: "2026-12-01", quantity: 30, amount: 2700, odometer_km: 5000, full_tank: true, station: null, bill_no: null, km_per_unit: 12.34 };
  server({ "GET /fuel": [bill], "GET /vehicles": [VEHICLE] });
  show(<Fuel />, { ...ADMIN, role: "viewer" });
  await screen.findByText("12.3 km/L");
  expect(screen.queryByRole("button")).toBeNull();
});

test("a licence alert points at the driver, not at a vehicle", async () => {
  server({ "GET /alerts?open_only=true": [{ id: 1, vehicle_id: null, vehicle_name: null, plate: null, driver_name: "Ravi", type: "licence", severity: "warning", message: "Driving licence expires soon", created_at: new Date().toISOString(), resolved_at: null, acknowledged_at: null }] });
  show(<Alerts />);
  expect((await screen.findByRole("link", { name: "Ravi" })).getAttribute("href")).toBe("/drivers");
});

test("message settings leave out ways that are not set up", async () => {
  const mine = { available: { email: true, sms: false, whatsapp: false }, phone: null, level: "critical", email: false, sms: false, whatsapp: false, recent: [] };
  const calls = server({ "GET /me/notifications": mine, "PUT /me/notifications": () => ({ status: 204 }) });
  show(<Settings onUser={() => {}} />, { ...ADMIN, role: "viewer" });
  const card = within((await screen.findByText("Alerts sent to you")).closest("section")!);
  await userEvent.click(await card.findByLabelText("Email"));
  expect(card.queryByLabelText("SMS")).toBeNull();
  await userEvent.click(card.getByRole("button", { name: "Save" }));
  await card.findByText("Saved.");
  expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ phone: null, level: "critical", email: true, sms: false, whatsapp: false });
});
