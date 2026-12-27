import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import App from "../src/App";
import type { Config } from "../src/api";
import Approvals from "../src/pages/Approvals";
import Fuel from "../src/pages/Fuel";
import Login from "../src/pages/Login";
import VehicleForm from "../src/pages/VehicleForm";
import { sendChosen, sendProof } from "../src/Proofs";
import { ADMIN, server, show, VEHICLE } from "./helpers";

const CONFIG: Config = { demo_login: null, timezone: "Asia/Kolkata", password_reset: true, demo: false, signup: true, needs_first_admin: false, admin_two_step: false, all_features: true };
const GOOD = "Quiet-Teapot-3391";

test("a new person signs up, enters the code and is told to wait", async () => {
  const calls = server({ "POST /signup": () => ({ status: 204 }), "POST /signup/resend": () => ({ status: 204 }), "POST /signup/confirm": (b: { code: string }) => (b.code === "123456" ? { body: { waiting_for: "approval" } } : { status: 400, body: { detail: "That code is not right" } }) });
  render(<Login config={CONFIG} onDone={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: "Sign up" }));
  await userEvent.type(screen.getByLabelText("Your name"), "Asha Rao");
  await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "asha");
  const needs = within(screen.getByRole("list", { name: "The password needs" }));
  expect(needs.getAllByText(/missing/)).toHaveLength(5);
  await userEvent.clear(screen.getByLabelText("Password"));
  await userEvent.type(screen.getByLabelText("Password"), GOOD);
  expect(needs.queryByText(/missing/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Sign up" }));
  const code = await screen.findByLabelText("Code from the email");
  await userEvent.type(code, "111111");
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
  expect((await screen.findByRole("alert")).textContent).toContain("not right");
  await userEvent.click(screen.getByRole("button", { name: "Send a new code" }));
  await screen.findByText(/new code is on its way/);
  await userEvent.clear(code);
  await userEvent.type(code, "123456");
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await screen.findByRole("heading", { name: "Waiting for approval" });
  expect(calls.at(-1)!.body).toEqual({ email: "asha@example.com", password: GOOD, code: "123456" });
});

test("someone who has not confirmed their address lands on the code page after signing in", async () => {
  server({ "POST /login": { waiting_for: "email" } });
  render(<Login config={CONFIG} onDone={() => {}} />);
  await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
  await userEvent.type(screen.getByLabelText("Password"), GOOD);
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByLabelText("Code from the email");
});

test("without email there is no sign-up, and an empty server asks for its first administrator", async () => {
  const { rerender } = render(<Login config={{ ...CONFIG, signup: false }} onDone={() => {}} />);
  expect(screen.queryByRole("button", { name: "Sign up" })).toBeNull();
  const calls = server({ "POST /first-admin": ADMIN });
  const done = vi.fn();
  rerender(<Login key="first" config={{ ...CONFIG, needs_first_admin: true }} onDone={done} />);
  await userEvent.type(screen.getByLabelText("Set-up code"), "ABCD-1234");
  await userEvent.type(screen.getByLabelText("Your name"), "Mo");
  await userEvent.type(screen.getByLabelText("Email"), "boss@example.com");
  await userEvent.type(screen.getByLabelText("Password"), GOOD);
  await userEvent.click(screen.getByRole("button", { name: "Create administrator" }));
  await waitFor(() => expect(done).toHaveBeenCalledWith(ADMIN));
  expect(calls[0].body).toEqual({ name: "Mo", email: "boss@example.com", password: GOOD, setup_code: "ABCD-1234" });
});

test("a session that was replaced elsewhere says so on the sign-in page", async () => {
  let gone = false;
  const summary = { distance_today_km: 0, trips_today: 0, open_alerts: 0, critical_alerts: 0, waiting: 2 };
  server({ "GET /config": CONFIG, "GET /me": ADMIN, "GET /summary": summary, "GET /activity": () => (gone ? { status: 401, body: { detail: "You were signed out here because your account was signed in on another device." } } : { body: [] }) });
  gone = true;
  render(<MemoryRouter initialEntries={["/activity"]}><App /></MemoryRouter>);
  expect((await screen.findByRole("alert")).textContent).toContain("another device");
  expect(screen.getByRole("heading", { name: "Sign in to your fleet" })).toBeTruthy();
});

const RECORD = { kind: "vehicle", id: 7, name: "Van 1", facts: [["Plate", "KA 01 AB 0001"]], proofs: [{ id: 3, mime: "image/png", size: 10, uploaded_at: "2026-12-26T00:00:00Z" }], missing: [], entered_by: "Ravi", own: false, seen: "abc", paper: "registration certificate" };

test("a record is approved with exactly what was on the screen", async () => {
  const calls = server({ "GET /approvals": { people: [], records: [RECORD, { ...RECORD, id: 8, name: "Van 2", missing: ["the chassis number (VIN)"] }] }, "GET /branches": [], "POST /approvals/vehicle/7": () => ({ status: 204 }) });
  show(<Approvals />);
  expect((await screen.findByRole<HTMLButtonElement>("button", { name: "Approve Van 2" })).disabled).toBe(true);
  expect(screen.getAllByRole("img", { name: /registration certificate of Van 1/ })).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Approve Van 1" }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ seen: "abc" }));
});

test("a manager cannot approve their own entry, an administrator can", async () => {
  const data = { "GET /approvals": { people: [], records: [{ ...RECORD, own: true }] }, "GET /branches": [] };
  server(data);
  const { unmount } = show(<Approvals />, { ...ADMIN, role: "manager" });
  expect((await screen.findByRole<HTMLButtonElement>("button", { name: "Approve Van 1" })).disabled).toBe(true);
  expect(screen.getByText(/Someone else must approve it/)).toBeTruthy();
  unmount();
  show(<Approvals />);
  expect((await screen.findByRole<HTMLButtonElement>("button", { name: "Approve Van 1" })).disabled).toBe(false);
});

test("someone who signed up gets a role, starting from the least", async () => {
  const calls = server({ "GET /approvals": { people: [{ id: 5, name: "Asha Rao", email: "asha@example.com", created_at: "2026-12-26T00:00:00Z" }], records: [] }, "GET /branches": [], "POST /users/5/approve": {} });
  show(<Approvals />);
  await userEvent.click(await screen.findByRole("button", { name: "Give Asha Rao access" }));
  await userEvent.click(screen.getByRole("button", { name: "Give access" }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ role: "viewer", branch_id: null }));
});

test("only approved vehicles take bills", async () => {
  const bill = { id: 9, vehicle_id: 7 };
  const calls = server({ "GET /vehicles": [{ ...VEHICLE, id: 1, name: "New", approved: false }, VEHICLE], "GET /fuel": [], "POST /fuel": bill });
  show(<Fuel />);
  await userEvent.click(await screen.findByRole("button", { name: "Add bill" }));
  const form = within(screen.getByRole("dialog"));
  expect(form.getAllByRole("option").map((o) => o.textContent)).toEqual(["Van 1, KA 01 AB 1"]);
  await userEvent.type(form.getByLabelText(/^Quantity/), "20");
  await userEvent.type(form.getByLabelText("Amount, ₹"), "1800");
  await userEvent.type(form.getByLabelText("Station"), "Town Fuels");
  await userEvent.type(form.getByLabelText("Bill number"), "A1");
  await userEvent.click(form.getByRole("button", { name: "Save bill" }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ vehicle_id: 7, station: "Town Fuels", bill_no: "A1" }));
});

test("made-up vehicles are not offered in real use, nor drivers who are not approved", async () => {
  server({ "GET /drivers": [{ id: 4, name: "Ravi", active: true, approved: false }, { id: 5, name: "Sana", active: true, approved: true }], "GET /branches": [] });
  show(<VehicleForm onClose={() => {}} onSaved={() => {}} />);
  const driver = await screen.findByLabelText(/^Driver/);
  expect(within(driver).getAllByRole("option").map((o) => o.textContent)).toEqual(["No driver", "Sana"]);
  expect(screen.queryByLabelText(/Simulate/)).toBeNull();
});

test("a refused photo does not hide that the record was saved", async () => {
  server({ "POST /fuel/9/proofs": () => ({ status: 409, body: { detail: "This very file was already used" } }) });
  const form = new FormData();
  expect(await sendChosen("fuel", 9, form)).toBe("");
  form.set("proof", new File(["x"], "bill.png", { type: "image/png" }));
  expect(await sendChosen("fuel", 9, form)).toContain("Saved, but without the photo: This very file was already used");
});

test("a file is sent as it is when it is small", async () => {
  const calls = server({ "POST /driver/2/proofs": { id: 1 } });
  await sendProof("driver", 2, new File(["abc"], "a.pdf", { type: "application/pdf" }));
  expect((calls[0].body as Blob).size).toBe(3);
});
