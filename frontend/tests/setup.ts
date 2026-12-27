import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// jsdom has no pop-up dialogs, so these do the part the app relies on.
HTMLDialogElement.prototype.showModal = function () { this.open = true; };
HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event("close")); };

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  history.replaceState(null, "", "/");
});
