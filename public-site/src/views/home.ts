import type { Areas, Card } from "@/api/client";
import { AGENTS_PAGE } from "@/content/agents";
import { HOME_PAGE } from "@/content/home";
import { MAX_RENTS, MIN_BEDS, money } from "./format";
import { html, type Html } from "./html";
import { siteImg } from "./layout";
import { card, homeKind, homes, photoImg, plate, safeImageUrl } from "./parts";

type Town = Areas["towns"][number];

/** Limits that keep the home page a page when there are many towns and districts. */
export const INDEX_TOWNS = 12;
export const INDEX_DISTRICTS = 14;
export const QUICK_TOWNS = 4;
const DATALIST_TOWNS = 200;

/** Towns with the most homes first; the API lists them by name. */
export function byCount(towns: readonly Town[]): Town[] {
  return [...towns].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

function options(pairs: readonly [string, string][]): Html[] {
  return pairs.map(([value, text]) => html`<option value="${value}">${text}</option>`);
}

/** The newest home that has a photo the page can show: the hero's photograph. */
export function heroHome(cards: readonly Card[]): Card | null {
  return cards.find((c) => c.photo && (safeImageUrl(c.photo.large_url) || safeImageUrl(c.photo.thumb_url))) ?? null;
}

/**
 * The homes under "Newest homes": the first four, leaving out the hero's home when there are
 * enough others to fill the row without it.
 */
export function newestHomes(cards: readonly Card[], hero: Card | null): Card[] {
  const others = hero ? cards.filter((c) => c.slug !== hero.slug) : [...cards];
  return (others.length >= 4 ? others : [...cards]).slice(0, 4);
}

function heroSection(towns: readonly Town[], hero: Card | null): Html {
  const text = HOME_PAGE.hero;
  const rents: [string, string][] = [["", "Any rent"], ...MAX_RENTS.map((v): [string, string] => [v, `Up to ${money(Number(v) * 100)} a month`])];
  const quick = towns.slice(0, QUICK_TOWNS);
  const per = hero?.rent_frequency === "weekly" ? "a week" : "pcm";
  return html`<section class="hero${hero ? "" : " hero--plain"}">
<div class="wrap">
<div class="hero__grid">
<h1 class="display hero__title">${text.heading}</h1>
<p class="lede hero__lede">${text.lede}</p>
<form class="searchslab hero__search on-dark" id="search" action="/to-rent" method="get" role="search">
<label class="searchslab__label" for="location">${text.label}</label>
<div class="plate-input"><input id="location" name="location" type="text" placeholder="${text.placeholder}" list="places" autocomplete="off" autocapitalize="characters" spellcheck="false" aria-describedby="location-hint"></div>
<datalist id="places">${towns.slice(0, DATALIST_TOWNS).map((t) => html`<option value="${t.name}">`)}</datalist>
<div class="searchslab__row">
<label class="field"><span class="field__label">${text.bedrooms}</span><select class="select" name="min_beds">${options([["", "Any"], ...MIN_BEDS])}</select></label>
<label class="field"><span class="field__label">${text.rent}</span><select class="select" name="max_rent_pcm">${options(rents)}</select></label>
<button class="btn btn--primary btn--lg" type="submit">${text.submit}</button>
</div>
<p class="searchslab__more" id="location-hint">${text.hint} <a href="/to-rent?near=#filters">${text.near}</a></p>
</form>
${
  quick.length
    ? html`<div class="quick hero__quick"><span class="quick__label">${text.quick}</span>${quick.map(
        (t) => html`<a href="/to-rent/${t.slug}">${plate(t.name, null, "md")}</a>`,
      )}</div>`
    : ""
}
${
  hero && hero.photo
    ? html`<figure class="photo hero__photo">
${photoImg(hero.photo, { sizes: "(min-width: 1000px) 520px, 92vw", lazy: false })}
<a class="hero__tag" href="/property/${hero.slug}">${plate(hero.area_label, hero.postcode_district, "sm")}<span>${homeKind(hero)}, <span class="num">${money(hero.rent_pence)}</span> ${per}</span><span class="hero__tag-more">${text.seeHome}</span></a>
</figure>`
    : ""
}
</div>
</div>
</section>`;
}

function districtLinks(town: Town, districts: Town["districts"], counted: boolean): Html[] {
  return districts.map((d) => {
    const href = `/to-rent/${town.slug}/${d.slug}`;
    return counted
      ? html`<li><a class="district" href="${href}" aria-label="${d.district}, ${homes(d.count)}">${plate(null, d.district)}<span>${d.count}</span></a></li>`
      : html`<li><a class="district" href="${href}">${plate(null, d.district)}</a></li>`;
  });
}

function townCount(town: Town, counted: boolean): Html | "" {
  return counted ? html`<span class="area__count">${homes(town.count)}</span>` : "";
}

/** The districts of a town with the most homes, kept in the order the API gives (natural order). */
export function topDistricts(town: Town, limit: number): Town["districts"] {
  if (town.districts.length <= limit) return town.districts;
  const keep = new Set([...town.districts].sort((a, b) => b.count - a.count).slice(0, limit).map((d) => d.slug));
  return town.districts.filter((d) => keep.has(d.slug));
}

/**
 * `anyHomes`: whether any home is listed at all, which no town in the list does not settle.
 * `counted`: whether the numbers beside the places can be shown (see `homeBody`).
 */
function areaIndex(towns: readonly Town[], anyHomes: boolean, counted: boolean): Html {
  const text = HOME_PAGE.areas;
  if (!towns.length) {
    // The list holds only places from the postcode data. Homes can be listed with none of
    // them in such a place; then "no homes are listed" would be untrue.
    const [title, words] = anyHomes ? [text.noAreas, text.noAreasText] : [text.none, text.noneText];
    return html`<div class="empty empty--first"><h3 class="h3">${title}</h3><p class="empty__text">${words}</p></div>`;
  }
  const shown = towns.slice(0, INDEX_TOWNS);
  const rest = towns.slice(INDEX_TOWNS);
  return html`<ul class="area-index">${shown.map((town) => {
    const districts = topDistricts(town, INDEX_DISTRICTS);
    const more =
      districts.length < town.districts.length
        ? html`<li class="area__all"><a class="link-quiet" href="/to-rent/${town.slug}">All ${town.districts.length} districts</a></li>`
        : "";
    return html`<li class="area">
<a class="area__town" href="/to-rent/${town.slug}">${plate(town.name, null, "lg")}${townCount(town, counted)}</a>
<ul class="area__districts" aria-label="Postcode districts in ${town.name}">${districtLinks(town, districts, counted)}${more}</ul>
</li>`;
  })}</ul>
${
  rest.length
    ? html`<details class="more"><summary class="more__toggle">${text.moreTowns} (${rest.length})</summary><div class="next__links next__links--towns more__body">${rest.map(
        (t) => html`<a class="area__town" href="/to-rent/${t.slug}">${plate(t.name, null, "md")}${townCount(t, counted)}</a>`,
      )}</div></details>`
    : ""
}`;
}

function newestSection(cards: readonly Card[], day: string): Html | "" {
  if (!cards.length) return "";
  const text = HOME_PAGE.newest;
  const [first, ...side] = cards;
  const body =
    first && side.length === 3
      ? html`<div class="newest">
<div class="newest__main">${card(first, { variant: "feature", sizes: "(min-width: 1000px) 720px, 92vw", day })}</div>
<div class="newest__side">${side.map((c) => card(c, { variant: "mini", sizes: "(max-width: 559px) 92vw, 400px", day }))}</div>
</div>`
      : html`<div class="cards-3">${cards.map((c) => card(c, { day }))}</div>`;
  return html`<section class="section section--tight" aria-labelledby="newest-title">
<div class="wrap">
<div class="section-head">
<h2 class="h2" id="newest-title">${text.heading}</h2>
<p><a class="link-quiet" href="/to-rent?sort=newest">${text.all}</a></p>
</div>
${body}
</div>
</section>`;
}

function howSection(): Html {
  const text = HOME_PAGE.how;
  return html`<section class="section section--paper" id="how" aria-labelledby="how-title">
<div class="wrap">
<div class="how">
<div class="how__intro">
<h2 class="h2" id="how-title">${text.heading}</h2>
<p class="lede">${text.lede}</p>
<div class="photo how__photo">${siteImg("int-living-plants", text.photoAlt, "(min-width: 1000px) 500px, 92vw", [1600, 1190])}</div>
</div>
<ol class="steps how__steps">
${text.steps.map((s) => html`<li class="step"><div><h3 class="step__title">${s.title}</h3><p class="step__text">${s.text}</p></div></li>`)}
<li class="step step--last"><div><h3 class="step__title">${text.last.title}</h3><p class="step__text">${text.last.text}</p>
<ul class="account-list">${text.last.list.map((item) => html`<li>${item}</li>`)}</ul></div></li>
</ol>
</div>
</div>
</section>`;
}

function saferSection(): Html {
  const text = HOME_PAGE.safer;
  return html`<section class="section section--ink on-dark" id="safer" aria-labelledby="safer-title">
<div class="wrap">
<div class="safer">
<div class="safer__intro">
<h2 class="h2" id="safer-title">${text.heading}</h2>
<p class="lede">${text.lede}</p>
</div>
<div class="safer__body">
<ul class="safer__list">
${text.items.map((item) => html`<li class="safer__item"><h3 class="h3">${item.title}</h3><p>${item.text}</p></li>`)}
</ul>
<p class="safer__note">${text.note}</p>
</div>
</div>
</div>
</section>`;
}

function pointerSection(): Html {
  const text = HOME_PAGE.pointer;
  return html`<section class="section section--tight section--flush" aria-labelledby="agents-title">
<div class="wrap">
<div class="pointer">
<div>
<h2 class="h2" id="agents-title">${text.heading}</h2>
<p class="lede">${text.lede}</p>
</div>
<a class="btn btn--secondary btn--lg" href="${AGENTS_PAGE.path}">${text.action}</a>
</div>
</div>
</section>`;
}

export type HomeView = { areas: Areas; newest: readonly Card[]; /** Every home listed, wherever it is. */ total: number; day: string };

/** The home page: search as the hero, browse by area, newest homes, how renting works, why it is safer. */
export function homeBody(view: HomeView): Html {
  const towns = byCount(view.areas.towns);
  const hero = heroHome(view.newest);
  const total = towns.reduce((sum, t) => sum + t.count, 0);
  // The areas count only homes the postcode data can place; the page of a town lists the others
  // too. When the two totals differ some number here would be lower than what its link shows,
  // and nothing says which, so all of them are left out.
  const counted = total === view.total;
  const inTowns = `in ${towns.length} ${towns.length === 1 ? "town" : "towns"} today.`;
  const text = HOME_PAGE.areas;
  return html`${heroSection(towns, hero)}

<section class="section section--tight" id="areas" aria-labelledby="areas-title">
<div class="wrap">
<div class="section-head">
<h2 class="h2" id="areas-title">${text.heading}</h2>
${
  towns.length
    ? html`<p class="small">${counted ? html`<span class="num">${total.toLocaleString("en-GB")}</span> ${total === 1 ? "home" : "homes"}` : "Homes"} ${inTowns} ${text.intro}</p>`
    : ""
}
</div>
${areaIndex(towns, view.newest.length > 0, counted)}
</div>
</section>

${newestSection(newestHomes(view.newest, hero), view.day)}

${howSection()}

${saferSection()}

${pointerSection()}`;
}
