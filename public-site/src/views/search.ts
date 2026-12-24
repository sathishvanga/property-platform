import type { Areas, Location, SearchOut } from "@/api/client";
import { SEARCH_PAGE } from "@/content/search";
import { activeFilters, DEFAULT_RADIUS, linkQuery, placeOnly, type ActiveFilter, type FieldErrors, type SearchState } from "@/lib/query";
import { date, FURNISHINGS, MAX_BEDS, miles, MIN_BEDS, money, PROPERTY_TYPES, RADII, SORTS } from "./format";
import { byCount } from "./home";
import { html, type Html } from "./html";
import { homes, plate, row, typedPlate } from "./parts";

type Town = Areas["towns"][number];
type District = Town["districts"][number];

/** Districts named above the results before the rest fold away. */
export const NARROW_DISTRICTS = 12;
const EMPTY_TOWNS = 8;
const DATALIST_TOWNS = 200;

export type SearchView = {
  /** The page's own path: the form's action and the base of every link. */
  path: string;
  /** The form as typed. On an area page the place fields are empty (the area is the place). */
  state: SearchState;
  errors: FieldErrors;
  areas: Areas;
  /** The town (and district) of an area page, or the town a typed place names. */
  town: Town | null;
  district: District | null;
  /** True on `/to-rent/{town}` and `/to-rent/{town}/{district}`. */
  areaPage: boolean;
  /** True when the address asked for a "near" search without naming the place yet. */
  nearAsked?: boolean;
  /** The results, or null when the filters could not be used. */
  out: SearchOut | null;
  suggestions: readonly Location[];
  day: string;
};

/* ---------- words for the filters in use ---------- */

function pounds(value: string): string {
  return money(Number(value) * 100);
}

/** What a filter in use reads as on its removable label. */
export function filterLabel(filter: ActiveFilter): string {
  const { key, value } = filter;
  switch (key) {
    case "radius_miles":
      return `Within ${miles(value)}`;
    case "min_rent_pcm":
      return `From ${pounds(value)} a month`;
    case "max_rent_pcm":
      return `Up to ${pounds(value)} a month`;
    case "min_beds":
      return value === "0" ? "Studio or more" : `${Number(value)} or more bedrooms`;
    case "max_beds":
      return value === "0" ? "Studio only" : `Up to ${Number(value)} ${value === "1" ? "bedroom" : "bedrooms"}`;
    case "property_type":
      return PROPERTY_TYPES[value] ?? value;
    case "furnishing":
      return FURNISHINGS[value] ?? value;
    case "available_by":
      return `Available by ${date(value)}`;
    default:
      return "Accepting applications";
  }
}

/* ---------- small form pieces ---------- */

function fieldError(errors: FieldErrors, field: string): Html | "" {
  const message = errors[field];
  return message ? html`<p class="error" id="${field}-error">${message}</p>` : "";
}

function described(errors: FieldErrors, field: string): Html | "" {
  return errors[field] ? html` aria-describedby="${field}-error" aria-invalid="true"` : "";
}

/** The options of a select. The value in use is offered even when it is not one of the choices. */
function options(pairs: readonly [string, string][], selected: string, label: (value: string) => string = (v) => v): Html[] {
  const known = pairs.some(([value]) => value === selected);
  const all = known || !selected ? pairs : [...pairs, [selected, label(selected)] as [string, string]];
  return all.map(([value, text]) => html`<option value="${value}"${value === selected ? html` selected` : ""}>${text}</option>`);
}

function checks(state: SearchState, field: "property_type" | "furnishing", labels: Record<string, string>): Html[] {
  const chosen = new Set(state[field]);
  return Object.entries(labels).map(
    ([value, text]) =>
      html`<label class="check"><input type="checkbox" name="${field}" value="${value}"${chosen.has(value) ? html` checked` : ""}><span>${text}</span></label>`,
  );
}

/** Hidden fields that carry a state through a small form (sort), leaving out the named keys. */
function hiddenFields(state: SearchState, skip: readonly string[]): Html[] {
  const params = new URLSearchParams(linkQuery({ ...state, page: "" }));
  return [...params.entries()].filter(([key]) => !skip.includes(key)).map(([key, value]) => html`<input type="hidden" name="${key}" value="${value}">`);
}

/* ---------- the filter form ---------- */

/**
 * The home page's "Search near a postcode instead" arrives with an empty `near`: the cursor
 * starts in that box. `data-focus` is where site.js puts it, as a browser leaves `autofocus`
 * alone when the address has a #fragment.
 */
function startsNear(view: SearchView): boolean {
  return !view.areaPage && !view.state.location && !view.state.near && view.nearAsked === true;
}

function placeGroup(view: SearchView): Html {
  const text = SEARCH_PAGE.filters;
  const { state, errors } = view;
  if (view.areaPage && view.town) {
    const shown = view.district ? plate(view.town.name, view.district.district, "md") : plate(view.town.name, null, "md");
    return html`<div class="filters__group"><p class="legend">${text.place}</p>
<div class="filters__place">${shown}<a class="link-quiet" href="/to-rent#search">${text.changePlace}</a></div></div>`;
  }
  const startNear = startsNear(view);
  const radius = state.radius_miles === DEFAULT_RADIUS ? "" : state.radius_miles;
  return html`<div class="filters__group"><fieldset class="fieldset"><legend class="legend">${text.where}</legend>
<label class="field"><span class="field__hint field__hint--above">${text.location}</span><input class="input" name="location" list="places" autocomplete="off" value="${state.location}"${described(errors, "location")}></label>${fieldError(errors, "location")}
<datalist id="places">${byCount(view.areas.towns)
    .slice(0, DATALIST_TOWNS)
    .map((t) => html`<option value="${t.name}">`)}</datalist>
<p class="filters__or">${text.or}</p>
<label class="field"><span class="field__hint field__hint--above">${text.near}</span><input class="input" name="near" autocomplete="off" value="${state.near}"${described(errors, "near")}${startNear ? html` autofocus data-focus` : ""}></label>${fieldError(errors, "near")}
<label class="field field--gap"><span class="field__hint field__hint--above">${text.within}</span><select class="select" name="radius_miles"${described(errors, "radius_miles")}>${options(
    // The usual distance is sent as nothing at all, so a search with no place carries no distance.
    RADII.map((r): [string, string] => [r === DEFAULT_RADIUS ? "" : r, miles(r)]),
    radius,
    miles,
  )}</select></label>${fieldError(errors, "radius_miles")}
</fieldset></div>`;
}

function filterForm(view: SearchView): Html {
  const text = SEARCH_PAGE.filters;
  const { state, errors } = view;
  return html`<form class="filters" id="filters" action="${view.path}" method="get" aria-labelledby="filters-title">
<a class="filters__skip" href="#results">${text.skip}</a>
<div class="filters__head"><h2 class="h3" id="filters-title">${text.heading}</h2><a class="filters__close" href="#results"${startsNear(view) ? "" : html` data-focus`}>${text.close}</a></div>
<div class="filters__body">
${placeGroup(view)}
<fieldset class="fieldset filters__group"><legend class="legend">${text.rent}</legend>
<div class="pair">
<label class="field"><span class="visually-hidden">${text.minRent}</span><input class="input input--money num" name="min_rent_pcm" inputmode="numeric" placeholder="${text.least}" value="${state.min_rent_pcm}"${described(errors, "min_rent_pcm")}></label>
<label class="field"><span class="visually-hidden">${text.maxRent}</span><input class="input input--money num" name="max_rent_pcm" inputmode="numeric" placeholder="${text.most}" value="${state.max_rent_pcm}"${described(errors, "max_rent_pcm")}></label>
</div>${fieldError(errors, "min_rent_pcm")}${fieldError(errors, "max_rent_pcm")}</fieldset>
<fieldset class="fieldset filters__group"><legend class="legend">${text.bedrooms}</legend>
<div class="pair">
<label class="field"><span class="field__hint field__hint--above">${text.atLeast}</span><select class="select" name="min_beds"${described(errors, "min_beds")}>${options(
    [["", "Any"], ...MIN_BEDS.map(([v, t]): [string, string] => [v, t.replace(" or more", "")])],
    /^\d+$/.test(state.min_beds) ? state.min_beds : "",
  )}</select></label>
<label class="field"><span class="field__hint field__hint--above">${text.atMost}</span><select class="select" name="max_beds"${described(errors, "max_beds")}>${options(
    [["", "Any"], ...MAX_BEDS],
    /^\d+$/.test(state.max_beds) ? state.max_beds : "",
  )}</select></label>
</div>${fieldError(errors, "min_beds")}${fieldError(errors, "max_beds")}</fieldset>
<fieldset class="fieldset filters__group"><legend class="legend">${text.propertyType}</legend>
<div class="checks">${checks(state, "property_type", PROPERTY_TYPES)}</div>${fieldError(errors, "property_type")}</fieldset>
<fieldset class="fieldset filters__group"><legend class="legend">${text.furnishing}</legend>
${checks(state, "furnishing", FURNISHINGS)}${fieldError(errors, "furnishing")}</fieldset>
<div class="filters__group">
<label class="field"><span class="field__label">${text.availableBy}</span><input class="input" type="date" name="available_by" value="${state.available_by}"${described(errors, "available_by")}></label>${fieldError(errors, "available_by")}
<label class="check check--gap"><input type="checkbox" name="accepting_applications" value="on"${state.accepting_applications ? html` checked` : ""}><span>${text.accepting}</span></label>
</div>
${state.sort ? html`<input type="hidden" name="sort" value="${state.sort}">` : ""}
</div>
<div class="filters__foot"><a class="link-quiet" href="${clearHref(view)}">${text.clear}</a><button class="btn btn--primary btn--block" type="submit">${text.submit}</button></div>
</form>`;
}

/**
 * Where "Clear all" goes: the same place with nothing that shows as a filter label, so the
 * distance goes back to the usual one too. On `/to-rent` with no place, every home.
 */
export function clearHref(view: Pick<SearchView, "path" | "state" | "areaPage">): string {
  const query = linkQuery({ ...placeOnly(view.state), radius_miles: "", sort: "" });
  if (query || view.areaPage) return `${view.path}${query}`;
  return `${view.path}?sort=newest`;
}

/* ---------- heading ---------- */

function crumbs(view: SearchView): Html {
  const text = SEARCH_PAGE;
  const { town, district } = view;
  const tail =
    view.areaPage && town
      ? district
        ? html`<li><a href="/to-rent/${town.slug}">${town.name}</a></li><li aria-current="page">${district.district}</li>`
        : html`<li aria-current="page">${town.name}</li>`
      : html`<li aria-current="page">${text.crumbSearch}</li>`;
  return html`<nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="/to-rent">${text.crumbHome}</a></li>${tail}</ol></nav>`;
}

function districtLink(town: Town, d: District, current: District | null): Html {
  return html`<li><a class="district" href="/to-rent/${town.slug}/${d.slug}" aria-label="${d.district}, ${homes(d.count)}"${
    current?.slug === d.slug ? html` aria-current="true"` : ""
  }>${plate(null, d.district)}<span>${d.count}</span></a></li>`;
}

/** The districts of the town, to narrow to. A long list shows the busiest and folds the rest away. */
function narrow(view: SearchView): Html | "" {
  const { town, district } = view;
  if (!town || town.districts.length < 2) return "";
  const all = town.districts;
  let shown = all;
  if (all.length > NARROW_DISTRICTS) {
    const keep = new Set([...all].sort((a, b) => b.count - a.count).slice(0, NARROW_DISTRICTS).map((d) => d.slug));
    if (district) keep.add(district.slug);
    shown = all.filter((d) => keep.has(d.slug));
  }
  const label = district ? `Districts in ${town.name}` : SEARCH_PAGE.narrow;
  return html`<div class="narrow"><span class="narrow__label">${label}</span><ul class="area__districts">${shown.map((d) => districtLink(town, d, district))}</ul></div>
${
  shown.length < all.length
    ? html`<details class="more more--narrow"><summary class="more__toggle">All ${all.length} districts in ${town.name}</summary><ul class="area__districts more__body">${all.map(
        (d) => districtLink(town, d, district),
      )}</ul></details>`
    : ""
}`;
}

function heading(view: SearchView): Html {
  const text = SEARCH_PAGE;
  const { state, town, district } = view;
  if (view.areaPage && town) {
    return html`<h1 class="h1 search-head__title"><span>${text.inPlace}</span> ${plate(town.name, district ? district.district : null, "xl")}</h1>`;
  }
  if (state.near) return html`<h1 class="h1 search-head__title"><span>${text.nearPlace}</span> ${typedPlate(state.near, "xl")}</h1>`;
  if (state.location) {
    return html`<h1 class="h1 search-head__title"><span>${text.inPlace}</span> ${town ? plate(town.name, null, "xl") : typedPlate(state.location, "xl")}</h1>`;
  }
  return html`<h1 class="h1 search-head__title">${text.all}</h1>`;
}

/** The heading as plain words, for the document title: "Homes to rent in Reading". */
export function headingText(view: Pick<SearchView, "state" | "town" | "district" | "areaPage">): string {
  const text = SEARCH_PAGE;
  const { state, town, district } = view;
  if (view.areaPage && town) return district ? `${text.inPlace} ${district.district}, ${town.name}` : `${text.inPlace} ${town.name}`;
  if (state.near) return `${text.nearPlace} ${state.near}`;
  if (state.location) return `${text.inPlace} ${town ? town.name : state.location}`;
  return text.all;
}

/* ---------- the results column ---------- */

function radiusOf(state: SearchState): string {
  return state.radius_miles || DEFAULT_RADIUS;
}

function toolbar(view: SearchView, filters: readonly ActiveFilter[]): Html {
  const text = SEARCH_PAGE;
  const { state, town, district, out } = view;
  const total = out?.total ?? 0;
  let of: Html | "" = "";
  if (state.near) of = html` <span class="toolbar__of">within ${miles(radiusOf(state))}</span>`;
  else if (town && filters.length) {
    const whole = view.areaPage && district ? district : town;
    const name = view.areaPage && district ? district.district : town.name;
    if (whole.count >= total) of = html` <span class="toolbar__of">of ${whole.count.toLocaleString("en-GB")} in ${name}</span>`;
  }
  const sorts = Object.entries(SORTS).filter(([value]) => value !== "nearest" || Boolean(state.near));
  const sortForm =
    total > 1
      ? html`<form class="sort" action="${view.path}" method="get">${hiddenFields(state, ["sort", "page"])}
<label class="sort__label" for="sort">${text.sort.label}</label>
<select class="select" id="sort" name="sort" data-autosubmit>${options(sorts, sorts.some(([v]) => v === state.sort) ? state.sort : "newest")}</select>
<button class="btn btn--ghost" type="submit">${text.sort.submit}</button>
</form>`
      : "";
  return html`<div class="toolbar">
<p class="toolbar__count" role="status"><span class="num">${total.toLocaleString("en-GB")}</span> ${total === 1 ? "home" : "homes"}${of}</p>
<div class="toolbar__actions">
<a class="btn btn--secondary filters-open" href="#filters">${text.filters.open}${
    filters.length ? html` <span class="filters-open__n" aria-label="${filters.length} applied">${filters.length}</span>` : ""
  }</a>
${sortForm}
</div>
</div>`;
}

function chips(view: SearchView, filters: readonly ActiveFilter[]): Html | "" {
  if (!filters.length) return "";
  const text = SEARCH_PAGE.chips;
  return html`<ul class="chips" aria-label="${text.label}">
${filters.map(
  (f) =>
    html`<li><a class="chip" href="${view.path}${linkQuery(f.without) || emptyQuery(view)}"><span class="visually-hidden">${text.remove}</span>${filterLabel(f)}<span class="chip__x" aria-hidden="true"></span></a></li>`,
)}
<li><a class="chips__clear" href="${clearHref(view)}">${text.clear}</a></li>
</ul>`;
}

/** On `/to-rent` a link with no query would be the home page: keep the results with every home. */
function emptyQuery(view: Pick<SearchView, "areaPage">): string {
  return view.areaPage ? "" : "?sort=newest";
}

function pager(view: SearchView, out: SearchOut): Html | "" {
  if (out.total_pages <= 1) return "";
  const text = SEARCH_PAGE.pager;
  const { page } = out;
  const link = (to: number, rel: "prev" | "next", label: string) =>
    html`<a class="btn btn--secondary" href="${view.path}${linkQuery(view.state, { page: to > 1 ? String(to) : "" }) || emptyQuery(view)}" rel="${rel}">${label}</a>`;
  return html`<nav class="pager" aria-label="${text.label}">
${page > 1 ? link(page - 1, "prev", text.previous) : html`<span class="pager__gap"></span>`}
<span class="pager__where">Page ${page} of ${out.total_pages}</span>
${page < out.total_pages ? link(page + 1, "next", text.next) : html`<span class="pager__gap"></span>`}
</nav>`;
}

/** Other towns to try: the ones with the most homes, leaving out the town already searched. */
function townLinks(view: SearchView): Html[] {
  return byCount(view.areas.towns)
    .filter((t) => t.slug !== view.town?.slug)
    .slice(0, EMPTY_TOWNS)
    .map((t) => html`<a class="area__town" href="/to-rent/${t.slug}">${plate(t.name, null, "md")}<span class="area__count">${homes(t.count)}</span></a>`);
}

/** Nothing matched: say what was searched and offer the nearest ways on. */
function empty(view: SearchView, filters: readonly ActiveFilter[]): Html {
  const text = SEARCH_PAGE.empty;
  const { state, town, district } = view;
  const towns = townLinks(view);
  const browse = towns.length ? html`<li class="next__item"><h3 class="h4">${text.browse}</h3><div class="next__links next__links--towns">${towns}</div></li>` : "";

  // A place we do not have: suggest the ones that start the same way.
  if (state.location && !town && !view.areaPage) {
    return html`<section class="empty" aria-labelledby="empty-title">
<h2 class="h2 empty__title" id="empty-title">${text.notFound(state.location)}</h2>
${
  view.suggestions.length
    ? html`<p class="empty__text">${text.didYouMean}</p>
<div class="next__links next__links--suggest">${view.suggestions.map(
        (s) => html`<a href="/to-rent?location=${encodeURIComponent(s.name)}">${s.kind === "district" ? plate(null, s.name, "md") : plate(s.name, null, "md")}</a>`,
      )}</div>`
    : html`<p class="empty__text">${text.text(filters.length)}</p>`
}
${browse ? html`<ul class="next">${browse}</ul>` : ""}
</section>`;
  }

  const others = filters.filter((f) => f.key !== "radius_miles");
  let title: string;
  let drop: Html | "" = "";
  let further: Html | "" = "";
  if (state.near) {
    const radius = radiusOf(state);
    title = text.near(miles(radius), /\d/.test(state.near) ? state.near.toUpperCase() : state.near);
    const wider = RADII.filter((r) => Number(r) > Number(radius)).slice(0, 3);
    if (wider.length) {
      further = html`<li class="next__item"><h3 class="h4">${text.further}</h3><div class="next__links">${wider.map(
        (r) => html`<a class="btn btn--secondary" href="${view.path}${linkQuery({ ...state, page: "" }, { radius_miles: r })}">${miles(r)}</a>`,
      )}</div></li>`;
    }
    if (others.length) {
      drop = html`<li class="next__item"><h3 class="h4">${text.drop}</h3><div class="next__links"><a class="btn btn--secondary" href="${view.path}${linkQuery(placeOnly(state))}">${text.dropNear(miles(radius))}</a></div></li>`;
    }
  } else if (town) {
    const name = view.areaPage && district ? district.district : town.name;
    title = text.place(name);
    if (filters.length) {
      drop = html`<li class="next__item"><h3 class="h4">${text.dropFilters}</h3><div class="next__links"><a class="btn btn--secondary" href="${clearHref(view)}">${text.dropPlace(name)}</a></div></li>`;
    }
  } else if (filters.length) {
    title = text.filtered;
    drop = html`<li class="next__item"><h3 class="h4">${text.dropFilters}</h3><div class="next__links"><a class="btn btn--secondary" href="${clearHref(view)}">${text.dropAll}</a></div></li>`;
  } else {
    return html`<section class="empty" aria-labelledby="empty-title">
<h2 class="h2 empty__title" id="empty-title">${text.nothing}</h2>
<p class="empty__text">${text.nothingText}</p>
</section>`;
  }
  const ways = html`${further}${drop}${browse}`;
  return html`<section class="empty" aria-labelledby="empty-title">
<h2 class="h2 empty__title" id="empty-title">${title}</h2>
<p class="empty__text">${text.text(filters.length)}</p>
${ways.__html ? html`<ul class="next">${ways}</ul>` : ""}
</section>`;
}

/** The filters could not be used: say which, beside the form that shows each one in place. */
function invalid(view: SearchView): Html {
  const text = SEARCH_PAGE.invalid;
  const fields: Readonly<Record<string, string>> = text.fields;
  return html`<section class="empty empty--first" aria-labelledby="invalid-title" role="alert">
<h2 class="h2 empty__title" id="invalid-title">${text.heading}</h2>
<p class="empty__text">${text.text}</p>
<ul class="error-list">${Object.entries(view.errors).map(
    ([field, message]) => html`<li class="error">${fields[field] ? html`${fields[field]}: ` : ""}${message}</li>`,
  )}</ul>
<p class="empty__open"><a class="btn btn--secondary filters-open" href="#filters">${text.open}</a></p>
</section>`;
}

/** A results page: the place as a nameplate, filters beside the results, removable filters above them. */
export function searchBody(view: SearchView): Html {
  const filters = activeFilters(view.state);
  const { out } = view;
  return html`<div class="wrap">
${crumbs(view)}
<header class="search-head">
${heading(view)}
${narrow(view)}
</header>
<div class="search-layout">
${filterForm(view)}
<div class="search-main" id="results">
${
  out
    ? html`${toolbar(view, filters)}
${chips(view, filters)}
${out.total === 0 ? empty(view, filters) : html`<ul class="results">${out.items.map((item) => row(item, view.day))}</ul>${pager(view, out)}`}`
    : invalid(view)
}
</div>
</div>
</div>`;
}
