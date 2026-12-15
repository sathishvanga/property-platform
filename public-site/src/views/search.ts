import type { Card, Location, SearchOut } from "@/api/client";
import { linkQuery, type FieldErrors, type SearchState } from "@/lib/query";
import { bedrooms, distance, FURNISHINGS, PROPERTY_TYPES, RADII, rent, SORTS, money } from "./format";
import { html, raw, type Html } from "./html";
import { safeImageUrl } from "./listing";

function error(errors: FieldErrors, field: string): Html | string {
  const message = errors[field];
  return message ? html`<p class="error" id="${field}-error">${message}</p>` : "";
}

function described(errors: FieldErrors, field: string): Html | string {
  return errors[field] ? html` aria-describedby="${field}-error" aria-invalid="true"` : "";
}

function textField(state: SearchState, errors: FieldErrors, field: keyof SearchState, label: string, attrs = ""): Html {
  const value = state[field];
  return html`<div><label for="${field}">${label}</label><input id="${field}" name="${field}" value="${typeof value === "string" ? value : ""}"${described(errors, field)}${raw(attrs)}>${error(errors, field)}</div>`;
}

function select(state: SearchState, errors: FieldErrors, field: keyof SearchState, label: string, options: [string, string][]): Html {
  const current = state[field];
  return html`<div><label for="${field}">${label}</label><select id="${field}" name="${field}"${described(errors, field)}>${options.map(
    ([value, text]) => html`<option value="${value}"${current === value ? html` selected` : ""}>${text}</option>`,
  )}</select>${error(errors, field)}</div>`;
}

function checkboxes(state: SearchState, field: "property_type" | "furnishing", legend: string, labels: Record<string, string>): Html {
  const chosen = new Set(state[field]);
  return html`<fieldset><legend>${legend}</legend>${Object.entries(labels).map(
    ([value, text]) =>
      html`<label><input type="checkbox" name="${field}" value="${value}"${chosen.has(value) ? html` checked` : ""}> ${text}</label>`,
  )}</fieldset>`;
}

/** A plain GET form: filters live in the query string and work without JavaScript. */
export function searchForm(action: string, state: SearchState, errors: FieldErrors, towns: string[]): Html {
  return html`<form class="search" method="get" action="${action}" role="search">
${textField(state, errors, "location", "Town, area or postcode district", ' list="towns" autocomplete="off"')}
<datalist id="towns">${towns.map((t) => html`<option value="${t}">`)}</datalist>
${textField(state, errors, "near", "Or near a postcode or place")}
${select(state, errors, "radius_miles", "Within", [["", "3 miles"], ...RADII.map((r): [string, string] => [r, `${r} ${r === "1" ? "mile" : "miles"}`])])}
${textField(state, errors, "min_rent_pcm", "Min rent (£ a month)", ' inputmode="numeric"')}
${textField(state, errors, "max_rent_pcm", "Max rent (£ a month)", ' inputmode="numeric"')}
${textField(state, errors, "min_beds", "Min bedrooms", ' inputmode="numeric"')}
${textField(state, errors, "max_beds", "Max bedrooms", ' inputmode="numeric"')}
${textField(state, errors, "available_by", "Available by", ' type="date"')}
${select(state, errors, "sort", "Sort by", Object.entries(SORTS))}
${checkboxes(state, "property_type", "Property type", PROPERTY_TYPES)}
${checkboxes(state, "furnishing", "Furnishing", FURNISHINGS)}
<div><label><input type="checkbox" name="accepting_applications" value="on"${state.accepting_applications ? html` checked` : ""}> Accepting applications only</label></div>
<div><button type="submit">Search</button></div>
</form>`;
}

export function card(item: Card): Html {
  const monthly = item.rent_frequency === "weekly" ? html`<span class="muted"> (${money(item.rent_pcm_pence)} a month)</span>` : "";
  const thumb = item.photo ? safeImageUrl(item.photo.thumb_url) : null;
  return html`<li class="card">
${item.photo && thumb ? html`<img src="${thumb}" alt="" width="${item.photo.width}" height="${item.photo.height}" loading="lazy">` : ""}
<div>
<p class="price">${rent(item.rent_pence, item.rent_frequency)}${monthly}</p>
<h2><a href="/property/${item.slug}">${item.headline}</a></h2>
<p>${bedrooms(item.bedrooms)} ${(PROPERTY_TYPES[item.property_type] ?? item.property_type).toLowerCase()}, ${item.area_label}, ${item.town} ${item.postcode_district}</p>
${item.distance_miles !== null && item.distance_miles !== undefined ? html`<p class="muted">${distance(item.distance_miles)}</p>` : ""}
<p class="muted">Listed by ${item.advertiser_label}</p>
</div>
</li>`;
}

export function results(out: SearchOut, path: string, state: SearchState, suggestions: Location[]): Html {
  if (out.total === 0) {
    return html`<p class="notice">No homes match your search. Try a wider area or fewer filters.</p>
${suggestions.length ? html`<p>Did you mean: ${suggestions.map((s, i) => html`${i ? ", " : ""}<a href="/to-rent?location=${encodeURIComponent(s.name)}">${s.name}</a>`)}</p>` : ""}`;
  }
  const page = out.page;
  return html`<p>${out.total} ${out.total === 1 ? "home" : "homes"} to rent</p>
<ul class="cards">${out.items.map(card)}</ul>
<nav class="pages" aria-label="Pages">
${page > 1 ? html`<a href="${path}${linkQuery(state, { page: String(page - 1) })}" rel="prev">Previous</a>` : ""}
<span>Page ${page} of ${out.total_pages}</span>
${page < out.total_pages ? html`<a href="${path}${linkQuery(state, { page: String(page + 1) })}" rel="next">Next</a>` : ""}
</nav>`;
}
