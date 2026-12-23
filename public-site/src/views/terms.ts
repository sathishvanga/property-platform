import { isDraft, TERMS, TERMS_PAGE, TERMS_VERSION, versionLine } from "@/content/terms";
import { html, type Html } from "./html";

/** /terms: the version, a notice while the text is a draft, then the text (spec 12, D5). */
export function termsBody(version: string = TERMS_VERSION): Html {
  return html`<div class="wrap">
<article class="textpage">
<header class="textpage__head">
<h1 class="h1">${TERMS_PAGE.title}</h1>
<p class="small textpage__version">${versionLine(version)}</p>
${isDraft(version) ? html`<p class="notice">${TERMS_PAGE.draftNotice}</p>` : ""}
</header>
<div class="textpage__body">
${TERMS.map((section) => html`<section class="textpage__section"><h2 class="h3">${section.heading}</h2>${section.paragraphs.map((p) => html`<p>${p}</p>`)}</section>`)}
</div>
</article>
</div>`;
}
