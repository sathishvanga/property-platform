import type { SiteConfig } from "@/config";
import { AGENTS_PAGE } from "@/content/agents";
import { html, type Html } from "./html";

/** /for-letting-agents: what an agency gets, and the way in to sign-up in the app (spec 12, D6). */
export function agentsBody(cfg: SiteConfig): Html {
  return html`<article>
<h1>${AGENTS_PAGE.heading}</h1>
${AGENTS_PAGE.paragraphs.map((p) => html`<p>${p}</p>`)}
<p class="actions"><a class="button" href="${cfg.appUrl}${AGENTS_PAGE.action.appPath}">${AGENTS_PAGE.action.label}</a></p>
</article>`;
}
