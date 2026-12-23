import type { Areas, Card, Listing } from "@/api/client";
import type { SiteConfig } from "@/config";
import { ABOUT_AGENT, CLIENT_MONEY_SCHEMES, REDRESS_SCHEMES, withMembershipNumber } from "@/content/advertiser";
import { LISTING_PAGE } from "@/content/listing";
import { availableNow, date, FURNISHINGS, money, rent } from "./format";
import { html, type Html } from "./html";
import { card, door, homeKind, landlordTag, photoImg, plate, price, propertyType, safeImageUrl } from "./parts";

export { safeImageUrl };

/** The apply link is built from the slug when the API's path is not the expected relative path. */
function applyHref(listing: Listing, cfg: SiteConfig): string {
  const path = /^\/apply\/[A-Za-z0-9]+$/.test(listing.apply_path) ? listing.apply_path : `/apply/${listing.slug}`;
  return `${cfg.appUrl}${path}`;
}

// The limits the API puts on a fees link (spec 12, section 12), checked again here so the page
// never depends on them: https only, a host with a dot in it, no name before the host, no
// spaces or control characters and nothing that could break out of the attribute.
const FEES_URL_MAX = 300;
const FEES_URL_REFUSED = new Set(["<", ">", '"', "'", "`", "\\"]);

function plainCharacters(url: string): boolean {
  for (const ch of url) {
    const code = ch.codePointAt(0) ?? 0;
    if (code < 0x20 || code === 0x7f || /\s/.test(ch) || FEES_URL_REFUSED.has(ch)) return false;
  }
  return true;
}

/** The agent's fees link if it is a plain https web address; anything else is dropped. */
export function safeFeesUrl(url: string | null | undefined): string | null {
  if (!url || url.length > FEES_URL_MAX || !plainCharacters(url)) return null;
  const authority = /^https:\/\/([^/?#]+)/i.exec(url)?.[1];
  if (!authority || authority.includes("@")) return null;
  let host: string;
  try {
    host = new URL(url).hostname;
  } catch {
    return null;
  }
  return host.replace(/^\.+|\.+$/g, "").includes(".") ? url : null;
}

type Advertiser = NonNullable<Listing["advertiser"]>;
type Photo = Listing["photos"][number];

/* ---------- photos ---------- */

function shownPhotos(listing: Listing): Photo[] {
  return listing.photos.filter((p) => safeImageUrl(p.large_url) !== null);
}

/** One full-screen view per photo, opened by a plain link to its id (`:target`), no script needed. */
function viewer(photos: readonly Photo[]): Html[] {
  const text = LISTING_PAGE;
  const n = photos.length;
  return photos.map((photo, index) => {
    const i = index + 1;
    const previous =
      i > 1
        ? html`<a class="btn" href="#photo-${i - 1}" data-prev>${text.viewer.previous}</a>`
        : html`<a class="btn" aria-disabled="true" tabindex="-1" data-prev>${text.viewer.previous}</a>`;
    const next =
      i < n
        ? html`<a class="btn" href="#photo-${i + 1}" data-next>${text.viewer.next}</a>`
        : html`<a class="btn" aria-disabled="true" tabindex="-1" data-next>${text.viewer.next}</a>`;
    return html`<div class="viewer on-dark" id="photo-${i}" role="dialog" aria-modal="true" aria-label="${text.photo(i, n)}">
<div class="viewer__bar"><span class="viewer__where">${text.photo(i, n)}</span><a class="btn" href="#gallery" data-close data-focus>${text.viewer.close}</a></div>
<div class="viewer__stage">${photoImg(photo, { alt: text.photo(i, n), sizes: "100vw" })}</div>
${n > 1 ? html`<div class="viewer__nav">${previous}${next}</div>` : ""}
</div>`;
  });
}

function gallery(photos: readonly Photo[]): Html {
  const text = LISTING_PAGE;
  const n = photos.length;
  if (!n) {
    return html`<div class="gallery gallery--none" id="gallery"><div class="photo photo--none gallery__none">${door()}<span>No photo yet</span></div></div>`;
  }
  const items = photos.map((photo, index) => {
    const i = index + 1;
    const first = i === 1;
    return html`<a class="photo gallery__item" href="#photo-${i}">${photoImg(photo, {
      alt: text.photo(i, n),
      lazy: !first,
      sizes: first ? (n === 1 ? "(min-width: 700px) 94vw, 100vw" : "(min-width: 700px) 66vw, 88vw") : "(min-width: 700px) 33vw, 88vw",
    })}</a>`;
  });
  return html`<div class="gallery${n < 3 ? ` gallery--${n}` : ""}" id="gallery">
<div class="gallery__strip" tabindex="0" role="group" aria-label="${text.photos(n)}">${items}</div>
${n > 1 ? html`<a class="btn btn--on-dark gallery__count" href="#photo-1">${text.seeAll(n)}</a>` : ""}
</div>
${viewer(photos)}`;
}

/* ---------- rent and next steps ---------- */

export type PlaceHrefs = { town: string; district: string };

/**
 * Where a property page's links to its town and its postcode district lead: to the area page
 * when there is one, and to a search for the same words when there is not.
 *
 * Area pages exist only for the places the API lists (`areas`). A home whose postcode is not
 * in the postcode data (and every home in Northern Ireland) carries the town its advertiser
 * typed, which is listed nowhere, so its area pages would be 404s. `areas` is null when that
 * call failed or was too slow: then every link is a search, which always answers.
 */
export function placeHrefs(listing: Pick<Listing, "town" | "postcode_district">, areas: Areas | null): PlaceHrefs {
  const search = (place: string) => `/to-rent?location=${encodeURIComponent(place)}`;
  const same = (a: string, b: string) => a.trim().replace(/\s+/g, " ").toLowerCase() === b.trim().replace(/\s+/g, " ").toLowerCase();
  // By name, the way the area page searches: the page it leads to then shows this home.
  const town = areas?.towns.find((t) => same(t.name, listing.town)) ?? null;
  const district = town?.districts.find((d) => same(d.district, listing.postcode_district)) ?? null;
  return {
    town: town ? `/to-rent/${town.slug}` : search(listing.town),
    district: town && district ? `/to-rent/${town.slug}/${district.slug}` : search(listing.postcode_district),
  };
}

function actPanel(listing: Listing, cfg: SiteConfig, day: string, hrefs: PlaceHrefs): Html {
  const text = LISTING_PAGE;
  const deposit =
    listing.deposit_pence !== null && listing.deposit_pence !== undefined
      ? html`<div class="act__fact"><dt>${text.deposit}</dt><dd>${money(listing.deposit_pence)}</dd></div>`
      : "";
  const available = availableNow(listing.available_from, day) ? text.now : date(listing.available_from);
  const actions = listing.accepting_applications
    ? html`<div class="act__buttons">
<a class="btn btn--primary btn--lg btn--block" href="${applyHref(listing, cfg)}#viewing">${text.viewing}</a>
<a class="btn btn--secondary btn--lg btn--block" href="${applyHref(listing, cfg)}">${text.apply}</a>
</div>
<p class="act__small">${text.small}</p>`
    : html`<div class="act__closed">
<p class="status status--closed">${text.closed}</p>
<p>${text.closedText}</p>
</div>
<div class="act__buttons"><a class="btn btn--secondary btn--lg btn--block" href="${hrefs.district}">${text.otherHomes(listing.postcode_district)}</a></div>`;
  return html`<aside class="act" aria-label="${text.panel}">
<div class="act__top">
${price(listing, true)}
<dl class="act__facts">${deposit}<div class="act__fact"><dt>${text.availableFrom}</dt><dd>${available}</dd></div></dl>
${listing.accepting_applications ? html`<p class="status status--now act__status">${text.accepting}</p>` : ""}
</div>
${actions}
<p class="act__by">${text.listedBy} <strong>${listing.advertiser_label}</strong></p>
</aside>`;
}

/** The bar fixed to the foot of the screen on phones and tablets: the rent and the two actions. */
function actBar(listing: Listing, cfg: SiteConfig, day: string, hrefs: PlaceHrefs): Html {
  const text = LISTING_PAGE;
  const amount = `${money(listing.rent_pence)} ${listing.rent_frequency === "weekly" ? "a week" : "pcm"}`;
  if (!listing.accepting_applications) {
    return html`<div class="actbar actbar--closed" role="region" aria-label="${text.panel}">
<p class="actbar__line"><span class="actbar__price">${amount}</span><span class="status status--closed">${text.closed}</span></p>
<div class="actbar__buttons"><a class="btn btn--secondary" href="${hrefs.district}">${text.otherHomes(listing.postcode_district)}</a></div>
</div>`;
  }
  const available = availableNow(listing.available_from, day) ? "Available now" : `Available ${date(listing.available_from)}`;
  return html`<div class="actbar" role="region" aria-label="${text.panel}">
<p class="actbar__line"><span class="actbar__price">${amount}</span><span>${available}</span></p>
<div class="actbar__buttons"><a class="btn btn--primary" href="${applyHref(listing, cfg)}#viewing">${text.viewing}</a><a class="btn btn--secondary" href="${applyHref(listing, cfg)}">${text.apply}</a></div>
</div>`;
}

/* ---------- who is letting the home ---------- */

/**
 * Who advertises the home, and for a letting agent what it states about itself (spec 12, D29,
 * section 9.11). Shown as stated, never as checked. A private landlord, or an API that sends no
 * advertiser, shows the name and no stated details.
 */
function advertiserBlock(listing: Listing): Html {
  const text = ABOUT_AGENT;
  const advertiser: Advertiser | null | undefined = listing.advertiser;
  const head = (tag: Html | "") => html`<div class="advertiser__head"><p class="advertiser__name">${listing.advertiser_label}</p>${tag}</div>`;
  if (!advertiser || !advertiser.is_agent) {
    return html`<section aria-labelledby="adv-title">
<h2 class="h2 block__title" id="adv-title">${text.heading}</h2>
<div class="advertiser">
${head(advertiser ? landlordTag(listing.advertiser_label, false) : "")}
<p class="advertiser__foot advertiser__foot--plain">${advertiser ? html`<strong>${text.landlordLead}</strong> ${text.landlordText}` : text.notChecked}</p>
</div>
</section>`;
  }
  const scheme = (names: Readonly<Record<string, string>>, key: string, number: string | null | undefined) =>
    withMembershipNumber(names[key] ?? text.anotherScheme, (number ?? "").trim());
  const redress = advertiser.redress_scheme ? scheme(REDRESS_SCHEMES, advertiser.redress_scheme, advertiser.redress_number) : text.notRecorded;
  const clientMoney =
    advertiser.cmp_state === "no_client_money"
      ? text.noClientMoney
      : advertiser.cmp_state === "member" && advertiser.cmp_scheme
        ? scheme(CLIENT_MONEY_SCHEMES, advertiser.cmp_scheme, advertiser.cmp_number)
        : text.notRecorded;
  const feesUrl = safeFeesUrl(advertiser.fees_url);
  const fees = feesUrl ? html`<a href="${feesUrl}" rel="nofollow noopener noreferrer">${text.feesLink}</a>` : text.notRecorded;
  return html`<section aria-labelledby="adv-title">
<h2 class="h2 block__title" id="adv-title">${text.heading}</h2>
<div class="advertiser">
${head(html`<span class="tag">${text.agentTag}</span>`)}
<dl class="stated">
<div class="stated__row"><dt>${text.redress}</dt><dd>${redress}</dd></div>
<div class="stated__row"><dt>${text.clientMoney}</dt><dd>${clientMoney}</dd></div>
<div class="stated__row"><dt>${text.fees}</dt><dd>${fees}</dd></div>
</dl>
<p class="advertiser__foot"><strong>${text.statedLead}</strong> ${text.statedText}</p>
</div>
</section>`;
}

/* ---------- the page ---------- */

function keyFacts(listing: Listing, day: string): Html {
  const text = LISTING_PAGE.facts;
  const facts: [string, string][] = [
    [text.rent, rent(listing.rent_pence, listing.rent_frequency)],
    ...(listing.rent_frequency === "weekly" ? [[text.rentMonth, money(listing.rent_pcm_pence)] as [string, string]] : []),
    ...(listing.deposit_pence !== null && listing.deposit_pence !== undefined ? [[text.deposit, money(listing.deposit_pence)] as [string, string]] : []),
    [text.availableFrom, availableNow(listing.available_from, day) ? LISTING_PAGE.now : date(listing.available_from)],
    [text.bedrooms, listing.bedrooms === 0 ? "Studio" : String(listing.bedrooms)],
    [text.bathrooms, String(listing.bathrooms)],
    [text.type, propertyType(listing.property_type)],
    [text.furnishing, FURNISHINGS[listing.furnishing] ?? listing.furnishing],
    [text.added, date(listing.published_at)],
  ];
  return html`<section aria-labelledby="facts-title">
<div class="keyfacts">
<div class="keyfacts__head"><h2 class="h3" id="facts-title">${text.heading}</h2>${plate(listing.area_label, listing.postcode_district, "sm")}</div>
<dl class="keyfacts__grid">${facts.map(([k, v]) => html`<div class="keyfacts__cell"><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>
</div>
</section>`;
}

export type ListingView = {
  listing: Listing;
  cfg: SiteConfig;
  day: string;
  more: readonly Card[];
  /** The places with an area page, or null when they could not be had in time (see `placeHrefs`). */
  areas: Areas | null;
};

/** The property page: photos, the particulars, who is letting it, and the two actions always in reach. */
export function listingBody(view: ListingView): Html {
  const { listing, cfg, day, more } = view;
  const text = LISTING_PAGE;
  const hrefs = placeHrefs(listing, view.areas);
  return html`<div class="wrap">
<nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="/to-rent">${text.crumbHome}</a></li><li><a href="${hrefs.town}">${listing.town}</a></li><li><a href="${hrefs.district}">${listing.postcode_district}</a></li></ol></nav>
<header class="listing-head">
<p>${plate(listing.area_label, listing.postcode_district, "lg")}</p>
<h1 class="h1 listing-head__title">${listing.headline}</h1>
<p class="listing-head__sub">${homeKind(listing)} in ${listing.area_label}, ${listing.town}</p>
</header>
${gallery(shownPhotos(listing))}
<div class="listing">
<div class="listing__side">${actPanel(listing, cfg, day, hrefs)}</div>
${actBar(listing, cfg, day, hrefs)}
<div class="listing__main">
${keyFacts(listing, day)}
<section aria-labelledby="about-title">
<h2 class="h2 block__title" id="about-title">${text.about}</h2>
<div class="prose">${listing.description
    .split(/\n+/)
    .filter((para) => para.trim())
    .map((para) => html`<p>${para}</p>`)}</div>
</section>
<section aria-labelledby="where-title">
<h2 class="h2 block__title" id="where-title">${text.where.heading}</h2>
<div class="where">${plate(listing.town, listing.postcode_district, "md")}<p>${text.where.text(listing.postcode_district, listing.town)}</p></div>
</section>
${advertiserBlock(listing)}
<section aria-labelledby="safe-title">
<h2 class="h2 block__title" id="safe-title">${text.safety.heading}</h2>
<ul class="safety">
${text.safety.items.map((item) => html`<li class="safety__item"><p><strong>${item.lead}</strong> ${item.text}</p></li>`)}
</ul>
<div class="report-line"><p>${text.safety.reportPrompt}</p><a class="btn btn--ghost" href="/property/${listing.slug}/report" rel="nofollow">${text.safety.report}</a></div>
</section>
</div>
</div>
${
  more.length
    ? html`<section class="section section--tight section--flush" aria-labelledby="more-title">
<div class="section-head"><h2 class="h2" id="more-title">${text.more.heading(listing.town)}</h2><p><a class="link-quiet" href="${hrefs.town}">${text.more.all(listing.town)}</a></p></div>
<div class="cards-3">${more.map((c) => card(c, { day }))}</div>
</section>`
    : ""
}
</div>`;
}

/** What the report pages show of the listing: its first photo, where it is, its rent and who lists it. */
export function summaryCard(listing: Listing): Html {
  const photo = shownPhotos(listing)[0];
  const text = LISTING_PAGE;
  return html`<div class="summary-card">
${
  photo
    ? html`<div class="photo summary-card__photo">${photoImg(photo, { sizes: "(min-width: 1000px) 400px, 108px" })}</div>`
    : html`<div class="photo photo--none summary-card__photo">${door()}<span>No photo yet</span></div>`
}
<div class="summary-card__body">
<p>${plate(listing.area_label, listing.postcode_district, "sm")}</p>
<p class="h4">${listing.headline}</p>
<p class="small">${rent(listing.rent_pence, listing.rent_frequency)}, ${text.listedBy.toLowerCase()} ${listing.advertiser_label}</p>
</div>
</div>`;
}
