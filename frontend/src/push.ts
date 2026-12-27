import { api } from "./api";

type State = { on: boolean; key: string };

export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

/** iPhones offer notifications only to pages that were added to the Home Screen. */
export const needsHomeScreen = () => !pushSupported() && /iPhone|iPad/.test(navigator.userAgent);

const current = async () => (await navigator.serviceWorker.getRegistration("/"))?.pushManager.getSubscription() ?? null;

export async function pushState(): Promise<State> {
  const [{ key, devices }, sub] = await Promise.all([api<{ key: string; devices: number }>("/me/push"), current()]);
  return { key, on: !!sub && devices > 0 && Notification.permission === "granted" };
}

function bytes(base64url: string) {
  const raw = atob(base64url.replaceAll("-", "+").replaceAll("_", "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export async function switchOn(key: string) {
  if ((await Notification.requestPermission()) !== "granted") throw new Error("Notifications are blocked for this site. Allow them in the browser's site settings, then try again.");
  await navigator.serviceWorker.register("/sw.js");
  const { pushManager } = await navigator.serviceWorker.ready;
  await (await pushManager.getSubscription())?.unsubscribe(); // it may belong to an earlier key
  const sub = await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
  const { endpoint, keys } = sub.toJSON();
  try {
    await api("/me/push", "POST", { endpoint, keys });
  } catch (e) {
    await sub.unsubscribe();
    throw e;
  }
}

export async function switchOff() {
  const sub = pushSupported() ? await current() : null;
  if (!sub) return;
  await api("/me/push/remove", "POST", { endpoint: sub.endpoint });
  await sub.unsubscribe();
}
