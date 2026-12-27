import type { SearchQuery } from "@/api/client";

/** What the search form holds: strings exactly as typed (re-shown on errors). */
export type SearchState = {
  location: string;
  near: string;
  radius_miles: string;
  min_rent_pcm: string;
  max_rent_pcm: string;
  min_beds: string;
  max_beds: string;
  property_type: string[];
  furnishing: string[];
  available_by: string;
  accepting_applications: boolean;
  sort: string;
  page: string;
};

export type FieldErrors = Record<string, string>;

/** The distance the API searches within when a "near" search names none, in miles. */
export const DEFAULT_RADIUS = "3";

const TEXT = ["location", "near", "radius_miles", "min_rent_pcm", "max_rent_pcm", "min_beds", "max_beds", "available_by", "sort", "page"] as const;
const WHOLE = ["min_rent_pcm", "max_rent_pcm", "min_beds", "max_beds", "page"] as const;

export function readState(params: URLSearchParams): SearchState {
  const text = (k: string) => (params.get(k) ?? "").trim();
  // "£1,500" is how people write a rent.
  const rent = (k: "min_rent_pcm" | "max_rent_pcm") => text(k).replace(/^£/, "").replace(/[\s,]/g, "");
  return {
    location: text("location"),
    near: text("near"),
    radius_miles: text("radius_miles"),
    min_rent_pcm: rent("min_rent_pcm"),
    max_rent_pcm: rent("max_rent_pcm"),
    min_beds: text("min_beds"),
    max_beds: text("max_beds"),
    property_type: params.getAll("property_type").filter(Boolean),
    furnishing: params.getAll("furnishing").filter(Boolean),
    available_by: text("available_by"),
    accepting_applications: ["on", "true", "1"].includes(text("accepting_applications")),
    sort: text("sort"),
    page: text("page"),
  };
}

const FULL_POSTCODE = /^[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}$/i;

/** A whole postcode typed as the place: homes are searched near it, as a home's own postcode is
 * never shown and so cannot be matched. */
export function isFullPostcode(place: string): boolean {
  return FULL_POSTCODE.test(place.trim().replace(/\s+/g, " "));
}

/** The API query, or field errors for values that are not numbers at all. */
export function toQuery(state: SearchState): { query: SearchQuery; errors: FieldErrors } {
  const errors: FieldErrors = {};
  const query: Record<string, unknown> = {};
  for (const key of TEXT) {
    const value = state[key];
    if (!value) continue;
    if ((WHOLE as readonly string[]).includes(key)) {
      if (!/^\d{1,9}$/.test(value)) errors[key] = "Enter a whole number";
      else query[key] = Number(value);
    } else if (key === "radius_miles") {
      if (!/^\d+(\.\d+)?$/.test(value)) errors[key] = "Choose a radius";
      else query[key] = Number(value);
    } else {
      query[key] = value;
    }
  }
  if (state.property_type.length) query.property_type = state.property_type;
  if (state.furnishing.length) query.furnishing = state.furnishing;
  if (state.accepting_applications) query.accepting_applications = true;
  return { query: query as SearchQuery, errors };
}

/** Field errors from an API 422 (`loc: ["query", field]`). */
export function apiFieldErrors(errors: { loc: (string | number)[]; msg: string }[] | undefined): FieldErrors {
  const out: FieldErrors = {};
  for (const e of errors ?? []) {
    const field = String(e.loc[e.loc.length - 1] ?? "");
    if (field && !(field in out)) out[field] = e.msg;
  }
  return out;
}

/** Query string for a link that keeps the current filters (for example the next page). */
export function linkQuery(state: SearchState, overrides: Partial<Record<keyof SearchState, string>> = {}): string {
  const params = new URLSearchParams();
  for (const key of TEXT) {
    const value = overrides[key] ?? state[key];
    if (value) params.set(key, value);
  }
  state.property_type.forEach((v) => params.append("property_type", v));
  state.furnishing.forEach((v) => params.append("furnishing", v));
  if (state.accepting_applications) params.set("accepting_applications", "on");
  const text = params.toString();
  return text ? `?${text}` : "";
}

export function hasFilters(state: SearchState): boolean {
  return linkQuery({ ...state, page: "", sort: "" }) !== "";
}

const KEYS: readonly string[] = [...TEXT, "property_type", "furnishing", "accepting_applications"];

/**
 * True when the address carries a search: any filter, place, order or page number, even an
 * empty one (the home page's form sends its empty fields). `/to-rent` without one is the home
 * page; other parameters, such as a campaign tag, do not make it a search.
 */
export function isSearch(params: URLSearchParams): boolean {
  return KEYS.some((key) => params.has(key));
}

export const EMPTY_STATE: SearchState = {
  location: "",
  near: "",
  radius_miles: "",
  min_rent_pcm: "",
  max_rent_pcm: "",
  min_beds: "",
  max_beds: "",
  property_type: [],
  furnishing: [],
  available_by: "",
  accepting_applications: false,
  sort: "",
  page: "",
};

/** The place of a search and nothing else: what "Clear all filters" keeps. */
export function placeOnly(state: SearchState): SearchState {
  return { ...EMPTY_STATE, location: state.location, near: state.near, radius_miles: state.near ? state.radius_miles : "", sort: state.sort };
}

/** One filter in use, as a removable label: the state without it is where its link goes. */
export type ActiveFilter = { key: string; value: string; without: SearchState };

const WHOLE_NUMBER = /^\d{1,9}$/;

/**
 * The filters in use, in the order of the form. The place is not one of them (it is the
 * heading); values that are not usable (the form shows an error for those) are left out.
 */
export function activeFilters(state: SearchState): ActiveFilter[] {
  const out: ActiveFilter[] = [];
  const first: SearchState = { ...state, page: "" };
  const text = (key: "radius_miles" | "min_rent_pcm" | "max_rent_pcm" | "min_beds" | "max_beds" | "available_by", ok: boolean) => {
    if (state[key] && ok) out.push({ key, value: state[key], without: { ...first, [key]: "" } });
  };
  text("radius_miles", Boolean(state.near) && state.radius_miles !== DEFAULT_RADIUS && /^\d+(\.\d+)?$/.test(state.radius_miles));
  text("min_rent_pcm", WHOLE_NUMBER.test(state.min_rent_pcm));
  text("max_rent_pcm", WHOLE_NUMBER.test(state.max_rent_pcm));
  text("min_beds", WHOLE_NUMBER.test(state.min_beds));
  text("max_beds", WHOLE_NUMBER.test(state.max_beds));
  for (const key of ["property_type", "furnishing"] as const) {
    for (const value of state[key]) out.push({ key, value, without: { ...first, [key]: state[key].filter((v) => v !== value) } });
  }
  text("available_by", /^\d{4}-\d{2}-\d{2}$/.test(state.available_by));
  if (state.accepting_applications) out.push({ key: "accepting_applications", value: "on", without: { ...first, accepting_applications: false } });
  return out;
}
