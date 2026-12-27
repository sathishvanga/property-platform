import type { SiteConfig } from "@/config";
import { AGENTS_PAGE } from "@/content/agents";
import { FRAME, SITE_NAME, SITE_TAGLINE } from "@/content/site";
import { STATIC_PAGES } from "@/content/static-pages";
import { asset } from "@/lib/assets";
import { html, jsonForScript, type Html } from "./html";
import { door, type TownLink } from "./parts";

export { SITE_NAME };

/** How many towns the footer and the quick links name before "All areas". */
export const FOOTER_TOWNS = 4;

export type PageOptions = {
  title: string;
  description: string;
  /** Path of the canonical URL (no query except where the page is defined by it). */
  canonicalPath: string | null;
  noindex?: boolean;
  jsonLd?: unknown;
  /** The entry of the main menu this page belongs to. */
  current?: "rent" | "agents";
  bodyClass?: string;
  /** Towns with homes, most homes first, when the page already knows them (for the footer). */
  towns?: readonly TownLink[];
};

/** Where "Sign in" goes: the app, which shows its sign-in screen to a visitor who is signed out. */
export function signInHref(cfg: SiteConfig): string {
  return `${cfg.appUrl}/`;
}

/** Where "Create your agency account" goes: sign-up in the app, which asks for sign-in first. */
export function agencyHref(cfg: SiteConfig): string {
  return `${cfg.appUrl}${AGENTS_PAGE.action.appPath}`;
}

function wordmark(): Html {
  return html`<a class="wordmark" href="/to-rent" aria-label="${FRAME.home}">${door("wordmark__mark")}<span class="wordmark__name">${SITE_NAME}</span></a>`;
}

/** "Homes to rent" in the menu: every home, newest first (the wordmark goes to the home page). */
export const ALL_HOMES_HREF = "/to-rent?sort=newest";

function header(cfg: SiteConfig, current: PageOptions["current"]): Html {
  const link = (key: "rent" | "agents", href: string) =>
    html`<a class="site-nav__link" href="${href}"${key === current ? html` aria-current="page"` : ""}>${FRAME.nav[key]}</a>`;
  return html`<a class="skip" href="#main">${FRAME.skip}</a>
<header class="site-header">
<div class="wrap site-header__bar">
${wordmark()}
<nav class="site-nav" aria-label="Main">
${link("rent", ALL_HOMES_HREF)}
${link("agents", AGENTS_PAGE.path)}
<a class="btn btn--ghost site-nav__signin" href="${signInHref(cfg)}">${FRAME.nav.signIn}</a>
</nav>
<details class="menu">
<summary class="menu__toggle"><span class="menu__bars" aria-hidden="true"></span>${FRAME.menu}</summary>
<nav class="menu__panel" aria-label="Main, small screens">
<a href="${ALL_HOMES_HREF}">${FRAME.nav.rent}</a>
<a href="${AGENTS_PAGE.path}">${FRAME.nav.agents}</a>
<a href="${signInHref(cfg)}">${FRAME.nav.signIn}</a>
</nav>
</details>
</div>
</header>`;
}

function footer(cfg: SiteConfig, towns: readonly TownLink[]): Html {
  const text = FRAME.footer;
  const year = cfg.postcodeDataYear;
  return html`<footer class="site-footer">
<div class="wrap">
<div class="site-footer__top">
<div class="site-footer__brand">
${wordmark()}
<p class="site-footer__tagline">${SITE_TAGLINE}</p>
</div>
<div class="site-footer__cols">
<nav aria-label="${text.rent}"><p class="site-footer__title">${text.rent}</p><ul>${
    towns.length
      ? towns.slice(0, FOOTER_TOWNS).map((t) => html`<li><a href="/to-rent/${t.slug}">${t.name}</a></li>`)
      : html`<li><a href="/to-rent#search">${text.search}</a></li>`
  }<li><a href="/to-rent#areas">${text.allAreas}</a></li></ul></nav>
<nav aria-label="${text.renting}"><p class="site-footer__title">${text.renting}</p><ul><li><a href="/to-rent#how">${text.how}</a></li><li><a href="/to-rent#safer">${text.safe}</a></li><li><a href="${signInHref(cfg)}">${FRAME.nav.signIn}</a></li></ul></nav>
<nav aria-label="${text.agents}"><p class="site-footer__title">${text.agents}</p><ul>${STATIC_PAGES.slice(0, 1).map(
    ({ path, footer: label }) => html`<li><a href="${path}">${label}</a></li>`,
  )}<li><a href="${agencyHref(cfg)}">${AGENTS_PAGE.action.label}</a></li>${STATIC_PAGES.slice(1).map(
    ({ path, footer: label }) => html`<li><a href="${path}">${label}</a></li>`,
  )}</ul></nav>
</div>
</div>
<div class="site-footer__legal">
<p>Contains OS data &copy; Crown copyright and database right ${year}. Contains Royal Mail data &copy; Royal Mail copyright and database right ${year}. Source: Office for National Statistics licensed under the Open Government Licence v.3.0.</p>
</div>
</div>
</footer>`;
}

/**
 * The frame of every page. The stylesheet, the one script and the fonts are the site's own
 * files (`lib/assets.ts`): nothing is inline, so the page fits a policy that allows scripts and
 * fonts from this origin only. The structured data block is data, not script that runs.
 */
export function page(cfg: SiteConfig, options: PageOptions, body: Html): Html {
  return html`<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${options.title} | ${SITE_NAME}</title>
<meta name="description" content="${options.description}">
${options.canonicalPath ? html`<link rel="canonical" href="${cfg.siteUrl}${options.canonicalPath}">` : ""}
${options.noindex ? html`<meta name="robots" content="noindex">` : ""}
<link rel="icon" type="image/svg+xml" href="${asset("favicon.svg")}">
<link rel="preload" href="${asset("fonts/archivo-variable-latin.woff2")}" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="${asset("site.css")}">
<script src="${asset("site.js")}" defer></script>
${options.jsonLd ? html`<script type="application/ld+json">${jsonForScript(options.jsonLd)}</script>` : ""}
</head>
<body${options.bodyClass ? html` class="${options.bodyClass}"` : ""}>
${header(cfg, options.current)}
<main id="main">
${body}
</main>
${footer(cfg, options.towns ?? [])}
</body>
</html>
`;
}

/** A fixed photo of the site's own, from `public/site-assets/img/` in two sizes. */
export function siteImg(name: string, alt: string, sizes: string, dimensions: [number, number]): Html {
  const [width, height] = dimensions;
  return html`<img src="${asset(`img/${name}-large.webp`)}" srcset="${asset(`img/${name}-thumb.webp`)} 800w, ${asset(`img/${name}-large.webp`)} 1600w" sizes="${sizes}" alt="${alt}" width="${width}" height="${height}" loading="lazy" decoding="async">`;
}

