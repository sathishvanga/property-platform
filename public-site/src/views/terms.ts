import { isDraft, TERMS, TERMS_PAGE, versionLine } from "@/content/terms";
import { html, type Html } from "./html";

/** /terms: the version, a notice while the text is a draft, then the text (spec 12, D5). */
export function termsBody(): Html {
  return html`<article>
<h1>${TERMS_PAGE.title}</h1>
<p class="muted">${versionLine()}</p>
${isDraft() ? html`<p class="notice">${TERMS_PAGE.draftNotice}</p>` : ""}
${TERMS.map((section) => html`<h2>${section.heading}</h2>${section.paragraphs.map((p) => html`<p>${p}</p>`)}`)}
</article>`;
}
