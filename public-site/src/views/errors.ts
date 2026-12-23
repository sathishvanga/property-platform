import { ERROR_PAGES } from "@/content/errors";
import { html, type Html } from "./html";
import { plate, type TownLink } from "./parts";

export const GONE_TITLE = ERROR_PAGES.gone.title;

type Words = { title: string; plate: string; text: string; code?: string };

/**
 * One layout for the four error pages: a large plate, what happened, and a way on. The plate is
 * decoration (the heading says the same), so it is hidden from screen readers.
 */
function errorBody(words: Words, towns: readonly TownLink[], search: boolean): Html {
  return html`<div class="wrap">
<section class="notfound">
<p aria-hidden="true">${plate(words.plate, words.code ?? null, "", "notfound__plate")}</p>
<h1 class="h1">${words.title}</h1>
<p class="lede">${words.text}</p>
${search ? html`<div class="form__actions"><a class="btn btn--primary btn--lg" href="/to-rent#search">${ERROR_PAGES.search}</a></div>` : ""}
${
  search && towns.length
    ? html`<div class="quick quick--gap"><span class="quick__label">${ERROR_PAGES.quick}</span>${towns
        .slice(0, 4)
        .map((t) => html`<a href="/to-rent/${t.slug}">${plate(t.name, null, "md")}</a>`)}</div>`
    : ""
}
</section>
</div>`;
}

export function notFoundBody(towns: readonly TownLink[] = []): Html {
  return errorBody(ERROR_PAGES.notFound, towns, true);
}

export function goneBody(): Html {
  return errorBody(ERROR_PAGES.gone, [], true);
}

/** The API is down: no search to offer, only "try again". */
export function unavailableBody(): Html {
  return errorBody(ERROR_PAGES.unavailable, [], false);
}

export function rateLimitedBody(): Html {
  return errorBody(ERROR_PAGES.rateLimited, [], false);
}
