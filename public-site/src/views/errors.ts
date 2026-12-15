import { html, type Html } from "./html";

export const GONE_TITLE = "This property is no longer available";

export function goneBody(): Html {
  return html`<h1>${GONE_TITLE}</h1>
<p>It may have been let or taken off the market.</p>
<p><a class="button" href="/to-rent">Search homes to rent</a></p>`;
}

export function notFoundBody(): Html {
  return html`<h1>Page not found</h1>
<p>There are no homes listed here at the moment.</p>
<p><a class="button" href="/to-rent">Search homes to rent</a></p>`;
}

export function unavailableBody(): Html {
  return html`<h1>Temporarily unavailable</h1>
<p>We can't show homes to rent right now. Please try again in a few minutes.</p>`;
}

export function rateLimitedBody(): Html {
  return html`<h1>Too many requests</h1>
<p>Please wait a minute and try again.</p>`;
}
