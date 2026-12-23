import type { Listing } from "@/api/client";
import type { SiteConfig } from "@/config";
import { ABOUT_AGENT, CLIENT_MONEY_SCHEMES, REDRESS_SCHEMES, withMembershipNumber } from "@/content/advertiser";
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

/**
 * What the agent states about itself (spec 12, D29, section 9.11). Shown as stated, never as
 * checked; nothing for a private landlord or for an API that sends no advertiser.
 */
function aboutAgent(advertiser: Advertiser | null | undefined): Html | "" {
  if (!advertiser || !advertiser.is_agent) return "";
  const text = ABOUT_AGENT;
  const scheme = (names: Readonly<Record<string, string>>, key: string, number: string | null | undefined) =>
    withMembershipNumber(names[key] ?? text.anotherScheme, (number ?? "").trim());
  const redress = advertiser.redress_scheme
    ? scheme(REDRESS_SCHEMES, advertiser.redress_scheme, advertiser.redress_number)
    : text.notRecorded;
  const clientMoney =
    advertiser.cmp_state === "no_client_money"
      ? text.noClientMoney
      : `${text.clientMoney}: ${
          advertiser.cmp_state === "member" && advertiser.cmp_scheme
            ? scheme(CLIENT_MONEY_SCHEMES, advertiser.cmp_scheme, advertiser.cmp_number)
            : text.notRecorded
        }`;
  const feesUrl = safeFeesUrl(advertiser.fees_url);
  const fees = feesUrl ? html`<a href="${feesUrl}" rel="nofollow noopener noreferrer">${text.feesLink}</a>` : text.notRecorded;
  return html`<section aria-labelledby="about-agent">
<h2 id="about-agent">${text.heading}</h2>
<p class="muted">${text.asStated}</p>
<ul><li>${text.redress}: ${redress}</li><li>${clientMoney}</li><li>${text.fees}: ${fees}</li></ul>
</section>`;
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
${aboutAgent(listing.advertiser)}
${
  listing.accepting_applications
    ? html`<p class="actions"><a class="button" href="${applyHref(listing, cfg)}">Apply for this home</a> <a class="button secondary" href="${applyHref(listing, cfg)}#viewing">Request a viewing</a></p>`
    : html`<p class="notice">This home is not accepting applications at the moment.</p>`
}
<p><a href="/property/${listing.slug}/report" rel="nofollow">Report this listing</a></p>
</article>`;
}
