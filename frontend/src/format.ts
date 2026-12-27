let zone: string | undefined;
export const setTimeZone = (tz: string) => { zone = tz; };

const fmt = (o: Intl.DateTimeFormatOptions) => (iso: string) => new Intl.DateTimeFormat("en-GB", { timeZone: zone, ...o }).format(new Date(iso));
export const dateTime = fmt({ day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const clock = fmt({ hour: "2-digit", minute: "2-digit" });
/** For plain dates, which have no time zone. */
export const day = (iso: string) => new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" }).format(new Date(iso));
export const shortDay = (iso: string) => new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" }).format(new Date(iso));

/** Today in the fleet's time zone, moved by a number of days, as YYYY-MM-DD. */
export function today(offset = 0): string {
  const now = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  const d = new Date(now);
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

export const num = (n: number, digits = 0) => n.toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: digits });
export const km = (n: number, digits = 0) => `${num(n, digits)} km`;

export function duration(seconds: number): string {
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
export const between = (a: string, b: string | null) => (new Date(b ?? Date.now()).getTime() - new Date(a).getTime()) / 1000;

export function ago(iso: string | null): string {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
export const title = (s: string) => (s.charAt(0).toUpperCase() + s.slice(1)).replaceAll("_", " ");
