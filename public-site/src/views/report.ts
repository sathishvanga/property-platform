import type { FieldErrors } from "@/lib/query";
import { REPORT_REASONS } from "./format";
import { html, type Html } from "./html";

export type ReportValues = { reason: string; note: string; contact_email: string };

function fieldError(errors: FieldErrors, field: string): Html | string {
  return errors[field] ? html`<p class="error" id="${field}-error">${errors[field]}</p>` : "";
}

export function reportForm(slug: string, headline: string, values: ReportValues, errors: FieldErrors, message: string | null): Html {
  return html`<h1>Report this listing</h1>
<p>${headline}</p>
${message ? html`<p class="notice" role="alert">${message}</p>` : ""}
<form method="post" action="/property/${slug}/report">
<fieldset><legend>What is wrong with it?</legend>
${Object.entries(REPORT_REASONS).map(
  ([value, text]) =>
    html`<label><input type="radio" name="reason" value="${value}" required${values.reason === value ? html` checked` : ""}> ${text}</label>`,
)}
</fieldset>${fieldError(errors, "reason")}
<div><label for="note">More detail (optional)</label><textarea id="note" name="note" maxlength="1000" rows="5">${values.note}</textarea>${fieldError(errors, "note")}</div>
<div><label for="contact_email">Your email, if you would like a reply (optional)</label><input id="contact_email" name="contact_email" type="email" value="${values.contact_email}">${fieldError(errors, "contact_email")}</div>
<div hidden><label for="website">Leave this empty</label><input id="website" name="website" tabindex="-1" autocomplete="off"></div>
<p><button type="submit">Send report</button></p>
</form>
<p><a href="/property/${slug}">Back to the listing</a></p>`;
}
