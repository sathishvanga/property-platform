import type { Listing } from "@/api/client";
import type { SiteConfig } from "@/config";
import { bedrooms, date, FURNISHINGS, money, PROPERTY_TYPES, rent } from "./format";
import { html, type Html } from "./html";

/** Only http(s) image addresses are ever put in an img src; anything else is dropped. */
export function safeImageUrl(url: string): string | null {
  return /^https?:\/\//i.test(url) ? url : null;
}

/** The apply link is built from the slug when the API's path is not the expected relative path. */
function applyHref(listing: Listing, cfg: SiteConfig): string {
  const path = /^\/apply\/[A-Za-z0-9]+$/.test(listing.apply_path) ? listing.apply_path : `/apply/${listing.slug}`;
  return `${cfg.appUrl}${path}`;
}

export function listingBody(listing: Listing, cfg: SiteConfig, notice: string | null): Html {
  const facts: [string, string][] = [
    ["Rent", rent(listing.rent_pence, listing.rent_frequency)],
    ...(listing.rent_frequency === "weekly" ? [["Per month", money(listing.rent_pcm_pence)] as [string, string]] : []),
    ...(listing.deposit_pence !== null && listing.deposit_pence !== undefined ? [["Deposit", money(listing.deposit_pence)] as [string, string]] : []),
    ["Available from", date(listing.available_from)],
    ["Bedrooms", bedrooms(listing.bedrooms)],
    ["Bathrooms", String(listing.bathrooms)],
    ["Type", PROPERTY_TYPES[listing.property_type] ?? listing.property_type],
    ["Furnishing", FURNISHINGS[listing.furnishing] ?? listing.furnishing],
  ];
  const photos = listing.photos.flatMap((p) => {
    const src = safeImageUrl(p.large_url);
    return src ? [{ p, src }] : [];
  });
  return html`${notice ? html`<p class="notice" role="status">${notice}</p>` : ""}
<article>
<h1>${listing.headline}</h1>
<p class="muted">${listing.area_label}, ${listing.town} ${listing.postcode_district}</p>
<div class="photos">${photos.map(
    ({ p, src }, i) => html`<img src="${src}" alt="Photo ${i + 1} of ${photos.length}" width="${p.width}" height="${p.height}"${i > 0 ? html` loading="lazy"` : ""}>`,
  )}</div>
<dl class="facts">${facts.map(([k, v]) => html`<div><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>
<h2>About this home</h2>
${listing.description.split(/\n+/).map((para) => html`<p>${para}</p>`)}
<div class="map" aria-label="Location">Around ${listing.postcode_district}, ${listing.town}. The exact address is shared by the advertiser.</div>
<p class="muted">Listed by ${listing.advertiser_label}</p>
${
  listing.accepting_applications
    ? html`<p class="actions"><a class="button" href="${applyHref(listing, cfg)}">Apply for this home</a> <a class="button secondary" href="${applyHref(listing, cfg)}#viewing">Request a viewing</a></p>`
    : html`<p class="notice">This home is not accepting applications at the moment.</p>`
}
<p><a href="/property/${listing.slug}/report" rel="nofollow">Report this listing</a></p>
</article>`;
}
