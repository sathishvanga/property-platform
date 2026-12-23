import type { SiteConfig } from "@/config";
import { AGENTS_PAGE } from "@/content/agents";
import { html, type Html } from "./html";
import { agencyHref, ALL_HOMES_HREF, signInHref, siteImg } from "./layout";
import { plate } from "./parts";

/** The example advert beside the heading: made-up details and a stock photo, labelled as an example. */
function preview(): Html {
  const p = AGENTS_PAGE.preview;
  return html`<div class="agent-hero__preview">
<article class="home-card home-card--example" aria-label="${p.label}">
<div class="photo home-card__photo">${siteImg("int-living-blue-sofa", p.photoAlt, "(min-width: 1000px) 400px, 92vw", [1600, 1068])}</div>
<div class="home-card__body">
<div class="home-card__top"><p class="price"><span class="price__amount">${p.price}</span> <span class="price__per">${p.per}</span></p><span class="home-card__place">${plate(p.area, p.district, "sm")}<span class="home-card__town">${p.town}</span></span></div>
<h2 class="home-card__title">${p.headline}</h2>
<div class="home-card__meta"><ul class="facts-inline">${p.facts.map((f) => html`<li>${f}</li>`)}</ul><p class="status status--now">${p.status}</p></div>
<p class="home-card__by">${p.listedBy} <strong>${p.advertiser}</strong></p>
</div>
</article>
<p class="agent-hero__caption">${p.caption}</p>
</div>`;
}

/** /for-letting-agents: what an agency or a landlord can run here, and the way in to sign-up in the app (spec 12, D6). */
export function agentsBody(cfg: SiteConfig): Html {
  const text = AGENTS_PAGE;
  const create = agencyHref(cfg);
  return html`<div class="wrap">
<section class="agent-hero" aria-labelledby="agents-h1">
<div class="agent-hero__text">
<h1 class="display" id="agents-h1">${text.heading}</h1>
<p class="lede">${text.lede}</p>
<div class="agent-hero__actions"><a class="btn btn--primary btn--lg" href="${create}">${text.action.label}</a><a class="link-quiet" href="${signInHref(cfg)}">${text.signIn}</a></div>
</div>
${preview()}
</section>
</div>

<section class="section section--paper" aria-labelledby="run-title">
<div class="wrap">
<div class="section-head"><h2 class="h2" id="run-title">${text.run.heading}</h2><p class="small">${text.run.intro}</p></div>
<ol class="ledger">${text.run.stages.map((s) => html`<li class="ledger__row"><h3 class="h3">${s.title}</h3><p class="ledger__what">${s.text}</p></li>`)}</ol>
</div>
</section>

<section class="section" aria-labelledby="who-title">
<div class="wrap">
<div class="section-head"><h2 class="h2" id="who-title">${text.who.heading}</h2></div>
<div class="two-up">
${text.who.panels.map(
  (panel) => html`<div class="panel"><h3 class="h3">${panel.title}</h3><p>${panel.text}</p>
<ul class="ticks">${panel.ticks.map((tick) => html`<li>${tick}</li>`)}</ul></div>`,
)}
</div>
</div>
</section>

<section class="section section--ink on-dark" aria-labelledby="join-title">
<div class="wrap">
<div class="section-head"><h2 class="h2" id="join-title">${text.join.heading}</h2><p class="lede">${text.join.lede}</p></div>
<ol class="join">
${text.join.steps.map((s) => html`<li class="join__step"><div><h3 class="h3">${s.title}</h3><p>${s.text}</p></div></li>`)}
</ol>
</div>
</section>

<section class="section" aria-labelledby="nots-title">
<div class="wrap">
<div class="section-head"><h2 class="h2" id="nots-title">${text.nots.heading}</h2><p class="small">${text.nots.intro}</p></div>
<ul class="nots">${text.nots.rows.map((row) => html`<li class="nots__row"><h3 class="h3">${row.title}</h3><p>${row.text}</p></li>`)}</ul>
</div>
</section>

<div class="wrap">
<section class="cta on-dark" aria-labelledby="cta-title">
<div class="cta__text">
<p class="cta__tagline" id="cta-title">${text.cta.tagline}</p>
<p>${text.cta.text}</p>
<div class="cta__actions"><a class="btn btn--on-dark btn--lg" href="${create}">${text.action.label}</a><a href="${ALL_HOMES_HREF}">${text.cta.renters}</a></div>
</div>
<div class="photo cta__photo">${siteImg("int-flat-dining", text.cta.photoAlt, "(min-width: 900px) 520px, 92vw", [1600, 1066])}</div>
</section>
</div>`;
}
