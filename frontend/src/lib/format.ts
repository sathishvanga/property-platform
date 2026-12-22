const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WHOLE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 0, maximumFractionDigits: 0 });
const WITH_PENCE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const LONDON = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit" });
const LONDON_TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const LONDON_WALL = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
const POUNDS = /^(\d{1,9})(?:\.(\d{1,2}))?$/;
const GROUPED = /^\d{1,3}(,\d{3})+$/;

export function formatMoney(pence: number): string {
  return pence % 100 === 0 ? WHOLE.format(pence / 100) : WITH_PENCE.format(pence / 100);
}

export function formatRent(pence: number, frequency: "monthly" | "weekly"): string {
  return `${formatMoney(pence)} / ${frequency === "weekly" ? "week" : "month"}`;
}

export function formatDate(iso: string): string {
  let year: number;
  let month: number;
  let day: number;
  const dateOnly = DATE_ONLY.exec(iso);
  if (dateOnly) {
    year = Number(dateOnly[1]);
    month = Number(dateOnly[2]);
    day = Number(dateOnly[3]);
    const probe = new Date(Date.UTC(year, month - 1, day));
    if (month < 1 || month > 12 || probe.getUTCMonth() !== month - 1 || probe.getUTCDate() !== day) return iso;
  } else {
    const when = new Date(iso);
    if (Number.isNaN(when.getTime())) return iso;
    const parts = Object.fromEntries(LONDON.formatToParts(when).map((p) => [p.type, p.value]));
    year = Number(parts.year);
    month = Number(parts.month);
    day = Number(parts.day);
  }
  return `${String(day).padStart(2, "0")} ${MONTHS[month - 1]} ${year}`;
}

/** "10:30": the time of a timestamp in London. */
export function formatTime(iso: string): string {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return iso;
  const parts = Object.fromEntries(LONDON_TIME.formatToParts(when).map((p) => [p.type, p.value]));
  return `${parts.hour}:${parts.minute}`;
}

/** "14 Jan 2027, 10:30" in London time. */
export function formatDateTime(iso: string): string {
  return `${formatDate(iso)}, ${formatTime(iso)}`;
}

function londonOffsetMinutes(utcMillis: number): number {
  const p = Object.fromEntries(LONDON_WALL.formatToParts(new Date(utcMillis)).map((x) => [x.type, x.value]));
  const wall = Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day), Number(p.hour), Number(p.minute));
  return Math.round((wall - utcMillis) / 60000);
}

/** A London date and wall-clock time as ISO 8601 with its offset: ("2027-06-14", "10:30") -> "2027-06-14T10:30:00+01:00". */
export function londonToIso(date: string, time: string): string {
  const [y, m, d] = date.split("-").map(Number);
  const [h, min] = time.split(":").map(Number);
  const wall = Date.UTC(y, m - 1, d, h, min);
  const offset = londonOffsetMinutes(wall - londonOffsetMinutes(wall) * 60000);
  const sign = offset < 0 ? "-" : "+";
  const abs = Math.abs(offset);
  return `${date}T${time}:00${sign}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
}

/** Same ceilings as the API: rent per period £1,000,000, yearly income £100m. */
export const MAX_RENT_PENCE = 100_000_000;
export const MAX_INCOME_PENCE = 10_000_000_000;

export function poundsToPence(input: string): number | null {
  const stripped = input.trim().replace(/^£\s*/, "");
  if (/\s/.test(stripped)) return null;
  const [whole, ...fraction] = stripped.split(".");
  if (whole.includes(",") && !GROUPED.test(whole)) return null;
  const match = POUNDS.exec([whole.replace(/,/g, ""), ...fraction].join("."));
  if (!match) return null;
  return Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
}

export function penceToPounds(pence: number): string {
  const pounds = Math.floor(pence / 100);
  const rest = pence % 100;
  return rest === 0 ? String(pounds) : `${pounds}.${String(rest).padStart(2, "0")}`;
}

export function todayIso(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${m}-${d}`;
}

/** Today's calendar date in London, the date the server uses for "not in the future" checks. */
export function londonTodayIso(now: Date = new Date()): string {
  const parts = Object.fromEntries(LONDON.formatToParts(now).map((p) => [p.type, p.value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}
