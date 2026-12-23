import type { SiteConfig } from "@/config";
import { STATIC_PAGES } from "@/content/static-pages";
import { html, jsonForScript, raw, type Html } from "./html";

export const SITE_NAME = "Property Platform";

const STYLE = `
*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;color:#1b2540;background:#f6f7fb}
a{color:#1d4ed8}header,footer,main{max-width:1100px;margin:0 auto;padding:16px}
header{display:flex;justify-content:space-between;align-items:center}header a{font-weight:700;text-decoration:none;color:#1b2540}
h1{font-size:1.6rem;margin:.5rem 0 1rem}h2{font-size:1.2rem}
form.search{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));background:#fff;padding:16px;border-radius:12px}
label{display:block;font-size:.9rem;font-weight:600}input,select{width:100%;padding:8px;border:1px solid #c7cbd6;border-radius:8px;font:inherit}
fieldset{border:1px solid #c7cbd6;border-radius:8px}fieldset label{font-weight:400;display:flex;gap:6px;align-items:center}fieldset input{width:auto}
.error{color:#b42318;font-size:.85rem}.notice{background:#fff;border-left:4px solid #1d4ed8;padding:12px;margin:12px 0}
button,.button{display:inline-block;background:#1d4ed8;color:#fff;border:0;border-radius:8px;padding:10px 16px;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}
.button.secondary{background:#fff;color:#1d4ed8;border:1px solid #1d4ed8}.actions{display:flex;flex-wrap:wrap;gap:8px}
ul.cards{list-style:none;padding:0;display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}
.card{background:#fff;border-radius:12px;overflow:hidden}.card img{width:100%;height:auto;aspect-ratio:3/2;object-fit:cover;display:block}.card div{padding:12px}
.price{font-weight:700;font-size:1.1rem}.muted{color:#5b6478;font-size:.9rem}
.photos{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}.photos img{width:100%;height:auto;border-radius:8px}
dl.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;background:#fff;padding:16px;border-radius:12px}dt{font-size:.85rem;color:#5b6478}dd{margin:0;font-weight:600}
.map{background:#e6e9f2;border-radius:12px;padding:24px;text-align:center;color:#5b6478}
nav.pages{display:flex;gap:12px;margin:16px 0}footer{font-size:.8rem;color:#5b6478}
`;

export type PageOptions = {
  title: string;
  description: string;
  /** Path of the canonical URL (no query except where the page is defined by it). */
  canonicalPath: string | null;
  noindex?: boolean;
  jsonLd?: unknown;
};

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
${options.jsonLd ? html`<script type="application/ld+json">${jsonForScript(options.jsonLd)}</script>` : ""}
<style>${raw(STYLE)}</style>
</head>
<body>
<header><a href="/to-rent">${SITE_NAME}</a><a href="/to-rent">Homes to rent</a></header>
<main>
${body}
</main>
<footer>
<p>${STATIC_PAGES.map(({ path, label }, i) => html`${i ? raw(" &middot; ") : ""}<a href="${path}">${label}</a>`)}</p>
<p>Contains OS data &copy; Crown copyright and database right ${cfg.postcodeDataYear}. Contains Royal Mail data &copy; Royal Mail copyright and database right ${cfg.postcodeDataYear}. Source: Office for National Statistics licensed under the Open Government Licence v.3.0.</p>
</footer>
</body>
</html>
`;
}
