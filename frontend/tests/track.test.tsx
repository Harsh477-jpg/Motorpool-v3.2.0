import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import Activity from "../src/pages/Activity";
import Settings from "../src/pages/Settings";
import Setup from "../src/pages/Setup";
import Track from "../src/pages/Track";
import { keep, saveDevice, toReading, waiting } from "../src/tracking";
import { ADMIN, server, show } from "./helpers";

const NOTICE = { version: "v1", text: "What is recorded", accepted: true };
const VAN = { name: "Van 1", plate: "KA 1", driver: "Asha", notice: NOTICE };
const KEY = "a".repeat(64), LINK = `#DEV-1.${KEY}`;
let fix: (p: object) => void, blocked: (e: object) => void;

beforeEach(() => {
  vi.stubGlobal("isSecureContext", true);
  Object.defineProperty(navigator, "geolocation", { configurable: true, value: { watchPosition: (ok: typeof fix, no: typeof blocked) => { fix = ok; blocked = no; return 1; }, clearWatch: () => {}, getCurrentPosition: () => {} } });
});
const at = (more = {}) => ({ coords: { latitude: 12.95, longitude: 77.6, accuracy: 8, speed: 10, heading: 90, ...more } });

test("a phone shares its trip, keeps readings while there is no signal, and says when the trip ends", async () => {
  history.replaceState(null, "", `/track${LINK}`);
  let signal = false;
  const calls = server({ "GET /device": VAN, "POST /device/telemetry": () => { if (!signal) throw new Error("no signal"); return { body: { accepted: true, commands: [] } }; } });
  render(<Track />);
  await screen.findByRole("heading", { name: "Van 1" });
  expect(location.hash).toBe(""); // the key does not stay in the address bar
  await userEvent.click(screen.getByRole("button", { name: "Start trip" }));
  await act(async () => fix(at()));
  expect(screen.getByText("36")).toBeTruthy();
  await screen.findByText("1 reading is waiting for a signal.");
  signal = true;
  await userEvent.click(screen.getByRole("button", { name: "End trip" }));
  await waitFor(() => expect(waiting()).toEqual([]));
  const sent = calls.filter((c) => c.method === "POST").slice(-2).map((c) => c.body);
  expect(sent).toMatchObject([{ lat: 12.95, speed_kmh: 36, heading: 90, ignition: true }, { lat: 12.95, speed_kmh: 0, ignition: false }]);
});

test("a blocked location stops the trip and explains what to do", async () => {
  history.replaceState(null, "", `/track${LINK}`);
  server({ "GET /device": VAN });
  render(<Track />);
  await userEvent.click(await screen.findByRole("button", { name: "Start trip" }));
  await act(async () => blocked({ code: 1 }));
  expect(screen.getByRole("alert").textContent).toContain("Location is blocked");
  expect(screen.getByRole("button", { name: "Start trip" })).toBeTruthy();
});

test("readings: vague fixes are dropped, and speed is worked out if the phone does not give it", () => {
  const c = { latitude: 12.95, longitude: 77.6, accuracy: 10, speed: null, heading: null };
  expect(toReading({ ...c, accuracy: 400 }, 0, null)).toBeNull();
  const first = toReading(c, 0, null)!;
  expect(first.speed_kmh).toBe(0);
  expect(toReading({ ...c, latitude: 12.951 }, 10000, first)!.speed_kmh).toBeCloseTo(40, 0); // 111 m in 10 s
  expect(toReading({ ...c, latitude: 12.95005 }, 10000, first)!.speed_kmh).toBe(0); // 6 m is within the error
});

test("a link for another vehicle does not inherit readings", () => {
  saveDevice(LINK);
  keep({ ts: "2026-12-25T10:00:00Z", lat: 1, lng: 1, speed_kmh: 0, ignition: true });
  expect(saveDevice(LINK)).toBeTruthy();
  expect(waiting()).toHaveLength(1);
  saveDevice(`#DEV-2.${KEY}`);
  expect(waiting()).toHaveLength(0);
  expect(saveDevice("#nonsense")).toBeNull();
});

test("adding a person without a password offers a link to send them", async () => {
  const made = { ...ADMIN, id: 9, name: "Ravi", email: "r@x.in", role: "viewer", invited: true };
  let people = [ADMIN] as object[];
  const calls = server({
    "GET /me/notifications": { available: { email: false, sms: false, whatsapp: false }, phone: null, level: "critical", email: false, sms: false, whatsapp: false, recent: [] },
    "GET /users": () => ({ body: people }), "GET /branches": [], "GET /trackers/unlinked": { enabled: false, trackers: [] },
    "POST /users": () => { people = [ADMIN, made]; return { status: 201, body: made }; }, "POST /users/9/link": { path: "/reset#token", days: 3 },
  });
  show(<Settings onUser={() => {}} />);
  await userEvent.click(await screen.findByRole("button", { name: "Add person" }));
  await userEvent.type(screen.getByLabelText("Name"), "Ravi");
  await userEvent.type(screen.getByLabelText("Email"), "r@x.in");
  await userEvent.click(screen.getAllByRole("button", { name: "Add person" }).at(-1)!);
  await userEvent.click(await screen.findByRole("button", { name: "Make a link" }));
  expect((await screen.findByLabelText<HTMLInputElement>("Password link")).value).toBe(`${location.origin}/reset#token`);
  expect(calls.find((c) => c.path === "/users" && c.method === "POST")!.body).toMatchObject({ password: null });
});

test("the sample fleet is only removed after a second yes", async () => {
  const calls = server({ "GET /setup": { items: [{ key: "email", title: "Email", done: false, detail: "Needs a mail account", path: null }], sample_vehicles: 12 }, "DELETE /setup/sample": () => ({ status: 204 }) });
  show(<Setup />);
  await userEvent.click(await screen.findByRole("button", { name: "Remove…" }));
  expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Remove sample fleet" }));
  await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
});

test("activity loads older entries from where the list ends", async () => {
  const row = (id: number) => ({ id, at: "2026-12-25T10:00:00Z", user_name: "Asha", action: "changed", kind: "vehicle", name: `Van ${id}`, detail: "" });
  server({ "GET /activity": Array.from({ length: 50 }, (_, i) => row(100 - i)), "GET /activity?before=51": [row(50)] });
  show(<Activity />);
  await userEvent.click(await screen.findByRole("button", { name: "Show older" }));
  await screen.findByText("Van 50");
  expect(screen.queryByRole("button", { name: "Show older" })).toBeNull();
});

test("an Android phone is offered the app, also where its browser cannot share", async () => {
  const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Linux; Android 14) Chrome/140 Mobile");
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: false });
  history.replaceState(null, "", `/track${LINK}`);
  server({ "GET /device": VAN });
  render(<Track />);
  const link = new URL(screen.getByRole("link", { name: "Open in the Motorpool app" }).getAttribute("href")!.split("#Intent")[0].replace("intent:", "http:"));
  expect(link.searchParams.get("server")).toBe(location.origin);
  expect(`#${link.searchParams.get("id")}.${link.searchParams.get("key")}`).toBe(LINK);
  expect(screen.getByRole("alert").textContent).toContain("Use the app instead");
  agent.mockRestore();
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
});

test("a driver reads and accepts the notice before the first trip, and once is enough without signal", async () => {
  history.replaceState(null, "", `/track${LINK}`);
  let accepted = false, signal = true;
  const calls = server({
    "GET /device": () => { if (!signal) throw new Error("no signal"); return { body: { ...VAN, notice: { ...NOTICE, accepted } } }; },
    "POST /device/notice": () => { accepted = true; return { status: 204 }; },
  });
  const page = render(<Track />);
  await screen.findByText("What is recorded");
  expect(screen.queryByRole("button", { name: "Start trip" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "I have read this and accept" }));
  await screen.findByRole("button", { name: "Start trip" });
  expect(calls.find((c) => c.method === "POST")!.body).toEqual({ version: "v1" });
  page.unmount();
  signal = false;
  render(<Track />);
  expect(screen.getByRole("button", { name: "Start trip" })).toBeTruthy();
});
