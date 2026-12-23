import type { Card } from "@/api/client";
import { ABOUT_AGENT } from "@/content/advertiser";
import { availableNow, bedrooms, date, distance, money, PROPERTY_TYPES } from "./format";
import { html, raw, type Html } from "./html";

/** Only http(s) image addresses are ever put in an img src; anything else is dropped. */
export function safeImageUrl(url: string): string | null {
  return /^https?:\/\//i.test(url) ? url : null;
}

/** The door mark of the wordmark: one inline drawing, also used where a home has no photo. */
export function door(className = ""): Html {
  return html`<svg${className ? html` class="${className}"` : ""} viewBox="0 0 24 28" aria-hidden="true" focusable="false">${raw(
    '<path d="M0 28V11a12 11 0 0 1 24 0v17z" fill="#14243a"/><path d="M4 28V11.5a8 7.5 0 0 1 16 0V28z" fill="#356ae6"/><rect x="8.2" y="15.6" width="7.6" height="2.2" rx="1.1" fill="#fff"/><circle cx="16.3" cy="21.6" r="1.25" fill="#fff"/>',
  )}</svg>`;
}

export type PlateSize = "" | "sm" | "md" | "lg" | "xl";

/**
 * The nameplate: a place name in plate lettering and, in red, a postcode district. Used wherever
 * a place is named. `name` is an area or town, `code` a district; either may be left out.
 */
export function plate(name: string | null, code: string | null = null, size: PlateSize = "", extra = ""): Html {
  const classes = ["plate", size ? `plate--${size}` : "", extra].filter(Boolean).join(" ");
  const parts: Html[] = [];
  if (name) parts.push(html`<span class="plate__name">${name}</span>`);
  if (code) parts.push(html`<span class="plate__code">${code}</span>`);
  return html`<span class="${classes}">${parts.map((part, i) => html`${i ? " " : ""}${part}`)}</span>`;
}

const OUTWARD = /^([A-Za-z]{1,2}[0-9][A-Za-z0-9]?)(?:\s+(.*))?$/;

/**
 * A plate for text a person typed: "rg4 7ab" shows RG4 in red and 7AB beside it, "rg4" is a
 * district on its own, anything else is a name.
 */
export function typedPlate(text: string, size: PlateSize = ""): Html {
  const found = OUTWARD.exec(text.trim());
  if (!found) return plate(text.trim(), null, size);
  const classes = ["plate", size ? `plate--${size}` : ""].filter(Boolean).join(" ");
  const rest = (found[2] ?? "").trim();
  return html`<span class="${classes}"><span class="plate__code">${found[1]}</span>${rest ? html` <span class="plate__name">${rest}</span>` : ""}</span>`;
}

type Photo = NonNullable<Card["photo"]>;

/** The thumbnail is at most 400 pixels on its long edge (the API's rule); the large one is given. */
function thumbWidth(photo: Photo): number {
  const long = Math.max(photo.width, photo.height, 1);
  return Math.max(1, Math.round((photo.width * Math.min(400, long)) / long));
}

export type ImgOptions = { alt?: string; sizes: string; lazy?: boolean; prefer?: "thumb" | "large" };

/** A listing photo: both sizes offered, the browser picks by the space the photo fills. */
export function photoImg(photo: Photo, options: ImgOptions): Html | "" {
  const large = safeImageUrl(photo.large_url);
  const thumb = safeImageUrl(photo.thumb_url);
  const src = options.prefer === "thumb" ? (thumb ?? large) : (large ?? thumb);
  if (!src) return "";
  const srcset = large && thumb ? html` srcset="${thumb} ${thumbWidth(photo)}w, ${large} ${Math.max(1, photo.width)}w" sizes="${options.sizes}"` : "";
  const loading = options.lazy === false ? html` fetchpriority="high"` : html` loading="lazy" decoding="async"`;
  return html`<img src="${src}"${srcset} alt="${options.alt ?? ""}" width="${photo.width}" height="${photo.height}"${loading}>`;
}

/** The photo of a card, or the "No photo yet" box that keeps the card's shape. */
export function photoBox(photo: Photo | null | undefined, className: string, options: ImgOptions): Html {
  const img = photo ? photoImg(photo, options) : "";
  if (!img) return html`<div class="photo photo--none ${className}">${door()}<span>No photo yet</span></div>`;
  return html`<div class="photo ${className}">${img}</div>`;
}

type Priced = Pick<Card, "rent_pence" | "rent_frequency" | "rent_pcm_pence">;

/** Rent as entered. Weekly rent also says what it comes to a month. */
export function price(item: Priced, long = false): Html {
  const weekly = item.rent_frequency === "weekly";
  const per = weekly ? "a week" : long ? "a month" : "pcm";
  return html`<p class="price"><span class="price__amount">${money(item.rent_pence)}</span> <span class="price__per">${per}</span>${
    weekly ? html`<span class="price__note">${money(item.rent_pcm_pence)} a month</span>` : ""
  }</p>`;
}

type Availability = { accepting_applications?: boolean | null; available_from?: string | null };

/**
 * When a home is free: a filled dot for now, a ring for a date, a square when the advertiser is
 * not taking applications. Nothing when the API sent neither field.
 */
export function status(item: Availability, day: string, long = false): Html | "" {
  if (item.accepting_applications === false) return html`<p class="status status--closed">Not accepting applications</p>`;
  if (!item.available_from) return "";
  if (availableNow(item.available_from, day)) return html`<p class="status status--now">Available now</p>`;
  return html`<p class="status">${long ? "Available from" : "Available"} ${date(item.available_from)}</p>`;
}

export function propertyType(value: string): string {
  return PROPERTY_TYPES[value] ?? value;
}

type Kind = Pick<Card, "bedrooms" | "property_type">;

/** "2 bed flat", "Studio flat", and plain "Studio" for a studio with no bedroom count to add. */
export function homeKind(item: Kind): string {
  if (item.bedrooms === 0 && item.property_type === "studio") return "Studio";
  return `${bedrooms(item.bedrooms)} ${propertyType(item.property_type).toLowerCase()}`;
}

function factsInline(item: Kind): Html {
  if (item.bedrooms === 0 && item.property_type === "studio") return html`<ul class="facts-inline"><li>Studio</li></ul>`;
  return html`<ul class="facts-inline"><li>${bedrooms(item.bedrooms)}</li><li>${propertyType(item.property_type)}</li></ul>`;
}

/**
 * The tag beside a private landlord's name. None for a letting agent, and none when the name
 * shown already is "Private landlord" (the name a landlord's adverts carry by default).
 */
export function landlordTag(label: string, isAgent: boolean | null | undefined): Html | "" {
  if (isAgent !== false) return "";
  if (label.trim().toLowerCase() === ABOUT_AGENT.landlordTag.toLowerCase()) return "";
  return html`<span class="tag">${ABOUT_AGENT.landlordTag}</span>`;
}

/** "Listed by" and the advertiser's name; a private landlord is tagged as one. */
export function byLine(item: Pick<Card, "advertiser_label"> & { advertiser_is_agent?: boolean | null }, className: string): Html {
  const tag = landlordTag(item.advertiser_label, item.advertiser_is_agent);
  return html`<p class="${className}">Listed by <strong>${item.advertiser_label}</strong>${tag ? html` ${tag}` : ""}</p>`;
}

/** The plate of a home and, beside it, its town (or how far away it is on a "near" search). */
function place(item: Card, size: PlateSize): Html {
  const beside = item.distance_miles !== null && item.distance_miles !== undefined ? `${distance(item.distance_miles)} away` : item.town;
  return html`<span class="home-card__place">${plate(item.area_label, item.postcode_district, size)}<span class="home-card__town">${beside}</span></span>`;
}

export type CardOptions = { variant?: "feature" | "mini"; level?: "h2" | "h3"; sizes?: string; day: string };

/** A home as an upright card (also the large "feature" and the small "mini" forms). */
export function card(item: Card, options: CardOptions): Html {
  const variant = options.variant;
  const level = options.level ?? "h3";
  const sizes = options.sizes ?? "(min-width: 1000px) 400px, 92vw";
  return html`<article class="home-card${variant ? ` home-card--${variant}` : ""}">
${photoBox(item.photo, "home-card__photo", { sizes, prefer: variant === "mini" ? "thumb" : "large" })}
<div class="home-card__body">
<div class="home-card__top">${price(item)}${place(item, "sm")}</div>
<${raw(level)} class="home-card__title"><a href="/property/${item.slug}">${item.headline}</a></${raw(level)}>
<div class="home-card__meta">${factsInline(item)}${status(item, options.day)}</div>
${byLine(item, "home-card__by")}
</div>
</article>`;
}

/** One search result: a roomy row on wide screens, a stacked card on phones. */
export function row(item: Card, day: string): Html {
  return html`<li><article class="home-row">
${photoBox(item.photo, "home-row__photo", { sizes: "(min-width: 1000px) 420px, (min-width: 700px) 45vw, 92vw" })}
<div class="home-row__body">
<div class="home-row__top">${price(item)}${place(item, "")}</div>
<h2 class="home-row__title"><a href="/property/${item.slug}">${item.headline}</a></h2>
<div class="home-row__meta">${factsInline(item)}${status(item, day)}</div>
${byLine(item, "home-row__by")}
</div>
</article></li>`;
}

/** URL part of a town or district, the same rule as the API: "Newcastle upon Tyne" is "newcastle-upon-tyne". */
export function areaSlug(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export type TownLink = { name: string; slug: string; count?: number };

/** "41 homes", "1 home". */
export function homes(n: number): string {
  return `${n.toLocaleString("en-GB")} ${n === 1 ? "home" : "homes"}`;
}
