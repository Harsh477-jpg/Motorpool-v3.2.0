import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import type { Config } from "../src/api";
import Login from "../src/pages/Login";
import Reset from "../src/pages/Reset";
import { ADMIN, server, show } from "./helpers";

const CONFIG: Config = { demo_login: null, timezone: "Asia/Kolkata", password_reset: true, demo: false, signup: true, needs_first_admin: false, admin_two_step: false, all_features: true };

async function password() {
  await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "a-long-password");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

test("signing in with two steps sends the password again with the code", async () => {
  const calls = server({ "POST /login": (b: { code?: string }) => (b.code === "123456" ? { body: ADMIN } : b.code ? { status: 401, body: { detail: "That code is not right" } } : { body: { two_step_needed: true } }) });
  const done = vi.fn();
  render(<Login config={CONFIG} onDone={done} />);
  await password();
  const code = await screen.findByLabelText(/Code from your authenticator/);
  await userEvent.type(code, "000000");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect((await screen.findByRole("alert")).textContent).toContain("not right");
  await userEvent.clear(code);
  await userEvent.type(code, "123456");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(done).toHaveBeenCalledWith(ADMIN);
  expect(calls.at(-1)!.body).toEqual({ email: "asha@example.com", password: "a-long-password", code: "123456" });
});

test("a wrong password shows the reason", async () => {
  server({ "POST /login": () => ({ status: 401, body: { detail: "Wrong email or password" } }) });
  render(<Login config={CONFIG} onDone={() => {}} />);
  await password();
  expect((await screen.findByRole("alert")).textContent).toBe("Wrong email or password");
});

test("a forgotten password asks for an email, or for the administrator when email is off", async () => {
  const calls = server({ "POST /password/forgot": () => ({ status: 204 }) });
  const { rerender } = render(<Login config={CONFIG} onDone={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: /Forgot/ }));
  await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Email me a link" }));
  expect((await screen.findByRole("status")).textContent).toContain("asha@example.com");
  expect(calls).toHaveLength(1);
  rerender(<Login key="again" config={{ ...CONFIG, password_reset: false }} onDone={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: /Forgot/ }));
  expect(screen.getByText(/Ask your administrator/)).toBeTruthy();
});

test("the reset page sends the token from the link, once both passwords match", async () => {
  history.replaceState(null, "", "/reset#the-token");
  const calls = server({ "POST /password/reset": () => ({ status: 204 }) });
  show(<Reset onDone={() => {}} />);
  await userEvent.type(screen.getByLabelText(/^New password(?! again)/), "brand-new-password");
  await userEvent.type(screen.getByLabelText("New password again"), "different-password");
  await userEvent.click(screen.getByRole("button", { name: "Save password" }));
  expect((await screen.findByRole("alert")).textContent).toContain("not the same");
  await userEvent.clear(screen.getByLabelText("New password again"));
  await userEvent.type(screen.getByLabelText("New password again"), "brand-new-password");
  await userEvent.click(screen.getByRole("button", { name: "Save password" }));
  await screen.findByText("Your password has been changed.");
  expect(calls.map((c) => c.body)).toEqual([{ token: "the-token", new: "brand-new-password" }]);
  expect(location.hash).toBe("");
});
