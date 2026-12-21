import type { components } from "@/api/schema";

export type FileOut = components["schemas"]["FileOut"];
export type DraftOut = components["schemas"]["DraftOut"];
export type Observation = { id: string; text: string; severity: "info" | "minor" | "attention" | "urgent"; follow_up: boolean; photo_ids: string[] };
export type Room = {
  id: string;
  name: string;
  condition: "good" | "fair" | "poor" | "not_inspected" | null;
  notes: string;
  inventory_changes: string;
  photo_ids: string[];
  observations: Observation[];
};
export type Meter = { id: string; type: "electricity" | "gas" | "water" | "heat" | "other"; label: string; serial: string; reading: string; unit: string; photo_id: string | null };
export type Draft = {
  revision: number;
  conducted_on: string;
  attendees: string;
  tenant_present: "yes" | "no" | "not_recorded";
  summary: string;
  rooms: Room[];
  meters: Meter[];
};

/** Limits shared with the API (spec 8b, section 5.5). */
export const LIMITS = { rooms: 40, observations: 30, meters: 10, roomPhotos: 30, observationPhotos: 10, roomName: 80, text: 2000, observation: 1000, attendees: 500, summary: 5000 };
export const READING = /^\d+(\.\d+)?$/;
export const METER_TYPES: Record<string, string> = { electricity: "Electricity", gas: "Gas", water: "Water", heat: "Heat", other: "Other" };

/** A random id for a new room, observation or meter (the API keeps the ids the editor sends). */
export function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function fromOut(out: DraftOut): Draft {
  const content = out.content as { rooms?: Room[]; meters?: Meter[] };
  return {
    revision: out.revision,
    conducted_on: out.conducted_on ?? "",
    attendees: out.attendees,
    tenant_present: out.tenant_present,
    summary: out.summary,
    rooms: content.rooms ?? [],
    meters: content.meters ?? [],
  };
}

export function toBody(d: Draft) {
  return {
    revision: d.revision,
    conducted_on: d.conducted_on || null,
    attendees: d.attendees,
    tenant_present: d.tenant_present,
    summary: d.summary,
    content: { rooms: d.rooms, meters: d.meters },
  };
}

export function emptyRoom(): Room {
  return { id: newId(), name: "", condition: null, notes: "", inventory_changes: "", photo_ids: [], observations: [] };
}

export function emptyObservation(): Observation {
  return { id: newId(), text: "", severity: "info", follow_up: false, photo_ids: [] };
}

export function emptyMeter(): Meter {
  return { id: newId(), type: "electricity", label: "", serial: "", reading: "", unit: "", photo_id: null };
}

/** Checks made before a save: the lengths the API refuses (spec 7.8). */
export function saveProblems(d: Draft): string[] {
  const found: string[] = [];
  if (d.attendees.trim().length > LIMITS.attendees) found.push("Who attended: Enter up to 500 characters");
  if (d.summary.trim().length > LIMITS.summary) found.push("Summary: Enter up to 5,000 characters");
  d.rooms.forEach((r, i) => {
    const name = r.name.trim() || `Room ${i + 1}`;
    if (r.name.trim() === "" || r.name.trim().length > LIMITS.roomName) found.push(`Room ${i + 1}: Enter a room name of up to 80 characters`);
    if (r.notes.trim().length > LIMITS.text || r.inventory_changes.trim().length > LIMITS.text) found.push(`${name}: Enter up to 2,000 characters`);
    r.observations.forEach((o) => {
      if (o.text.trim() === "" || o.text.trim().length > LIMITS.observation) found.push(`${name}: Describe the observation in up to 1,000 characters`);
    });
  });
  d.meters.forEach((m, i) => {
    if (m.reading !== "" && !READING.test(m.reading)) found.push(`Meter ${i + 1}: Enter the reading as digits, for example 012345.6`);
  });
  return found;
}

/** The extra rules for publishing (spec 7.4). */
export function publishProblems(d: Draft, today: string): string[] {
  const found = saveProblems(d);
  if (!d.conducted_on || d.conducted_on > today) found.unshift("Enter the date the inspection was carried out (not in the future)");
  if (d.rooms.length === 0) found.push("Add at least one room before publishing");
  else if (d.rooms.some((r) => r.condition === null)) found.push("Choose a condition for every room before publishing");
  d.meters.forEach((m, i) => {
    if (!READING.test(m.reading)) found.push(`Meter ${i + 1}: Enter the reading as digits, for example 012345.6`);
  });
  return Array.from(new Set(found));
}
