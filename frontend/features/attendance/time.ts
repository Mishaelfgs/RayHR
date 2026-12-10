/** Time helpers. Attendance times are shown and entered in the organisation's timezone,
 *  not the browser's, so a record means the same thing to everyone who looks at it. */

function parts(instant: Date, tz: string) {
  const p = new Intl.DateTimeFormat("en-GB", {
    timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  }).formatToParts(instant);
  const get = (t: string) => Number(p.find((x) => x.type === t)?.value ?? 0);
  return { y: get("year"), m: get("month"), d: get("day"), h: get("hour"), min: get("minute"), s: get("second") };
}

function offsetMinutes(instant: Date, tz: string): number {
  const x = parts(instant, tz);
  return (Date.UTC(x.y, x.m - 1, x.d, x.h, x.min, x.s) - instant.getTime()) / 60000;
}

/** "2026-12-10" + "09:30" in ``tz`` -> ISO instant with offset (as UTC). */
export function zonedIso(date: string, time: string, tz: string): string {
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm] = time.split(":").map(Number);
  const guess = Date.UTC(y, m - 1, d, hh, mm);
  let ts = guess - offsetMinutes(new Date(guess), tz) * 60000;
  ts = guess - offsetMinutes(new Date(ts), tz) * 60000;
  return new Date(ts).toISOString();
}

const pad = (n: number) => String(n).padStart(2, "0");

/** ISO instant -> { date: "YYYY-MM-DD", time: "HH:MM" } in ``tz``. */
export function zonedParts(iso: string, tz: string): { date: string; time: string } {
  const x = parts(new Date(iso), tz);
  return { date: `${x.y}-${pad(x.m)}-${pad(x.d)}`, time: `${pad(x.h)}:${pad(x.min)}` };
}

export const clockTime = (iso: string, tz: string) => zonedParts(iso, tz).time;

/** Adds a day to "YYYY-MM-DD". */
export function nextDay(date: string): string {
  const [y, m, d] = date.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + 1));
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`;
}

export function shiftDate(date: string, days: number): string {
  const [y, m, d] = date.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + days));
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`;
}

export function weekday(date: string): number {
  const [y, m, d] = date.split("-").map(Number);
  return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7; // Monday = 0
}

export function formatMinutes(n: number | null | undefined): string {
  if (n == null) return "—";
  const h = Math.floor(n / 60);
  const m = n % 60;
  return h ? `${h}h ${pad(m)}m` : `${m}m`;
}
