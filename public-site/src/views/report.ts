import type { Listing } from "@/api/client";
import { REPORT_PAGE } from "@/content/report";
import type { FieldErrors } from "@/lib/query";
import { html, type Html } from "./html";
import { summaryCard } from "./listing";

export type ReportValues = { reason: string; note: string; contact_email: string };

function fieldError(errors: FieldErrors, field: string): Html | "" {
  return errors[field] ? html`<p class="error" id="${field}-error" role="alert">${errors[field]}</p>` : "";
}

function described(errors: FieldErrors, field: string, hint: string): Html {
  return errors[field] ? html` aria-describedby="${hint} ${field}-error" aria-invalid="true"` : html` aria-describedby="${hint}"`;
}

function back(slug: string): Html {
  return html`<nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="/property/${slug}">${REPORT_PAGE.back}</a></li></ol></nav>`;
}

/**
 * The report form: a plain form post that works without script. `message` is a problem with
 * the whole form (too many reports); `errors` are beside their fields. What was typed comes back.
 */
export function reportForm(listing: Listing | null, slug: string, values: ReportValues, errors: FieldErrors, message: string | null): Html {
  const text = REPORT_PAGE;
  return html`<div class="wrap">
${back(slug)}
<div class="report-grid">
<div class="report-grid__head">
<h1 class="h1">${text.title}</h1>
<p class="lede">${text.lede}</p>
</div>
${listing ? html`<aside class="report-grid__what" aria-label="${text.what}">${summaryCard(listing)}</aside>` : ""}
<form class="form report-grid__form" method="post" action="/property/${slug}/report">
${message ? html`<p class="error error--box" role="alert">${message}</p>` : ""}
<fieldset class="fieldset"${errors.reason ? html` aria-describedby="reason-error"` : ""}><legend class="legend legend--lg">${text.legend}</legend>
${fieldError(errors, "reason")}
<div class="reasons">${text.reasons.map(
    (r) =>
      html`<label class="reason"><input type="radio" name="reason" value="${r.value}" required${values.reason === r.value ? html` checked` : ""}><span class="reason__text">${r.label}<span class="reason__hint">${r.hint}</span></span></label>`,
  )}</div>
</fieldset>
<label class="field"><span class="field__label">${text.note}</span>
<textarea class="textarea" name="note" maxlength="1000" rows="5"${described(errors, "note", "note-hint")}>${values.note}</textarea>
<span class="field__hint" id="note-hint">${text.noteHint}</span>${fieldError(errors, "note")}</label>
<label class="field field--narrow"><span class="field__label">${text.email}</span>
<input class="input" type="email" name="contact_email" autocomplete="email" value="${values.contact_email}"${described(errors, "contact_email", "email-hint")}>
<span class="field__hint" id="email-hint">${text.emailHint}</span>${fieldError(errors, "contact_email")}</label>
<div hidden><label for="website">${text.trap}</label><input id="website" name="website" tabindex="-1" autocomplete="off"></div>
<div class="form__actions"><button class="btn btn--primary btn--lg" type="submit">${text.submit}</button><a class="link-quiet" href="/property/${slug}">${text.cancel}</a></div>
</form>
<aside class="report-grid__note" aria-label="${text.paidLabel}">
<div class="aside-note"><h2 class="h4">${text.paid.heading}</h2><p>${text.paid.text}</p></div>
</aside>
</div>
</div>`;
}

/** The page after a report is sent. */
export function reportSent(listing: Listing, slug: string): Html {
  const text = REPORT_PAGE.sent;
  return html`<div class="wrap">
${back(slug)}
<div class="narrow-page">
<div class="narrow-page__main">
<div class="received" role="status">
<span class="received__tick" aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></span>
<h1 class="h1">${text.title}</h1>
<p class="lede">${text.lede}</p>
<ul class="received__list">
${text.list.map((item) => html`<li>${item}</li>`)}
</ul>
<div class="form__actions form__actions--gap"><a class="btn btn--primary" href="/property/${slug}">${REPORT_PAGE.back}</a><a class="btn btn--secondary" href="/to-rent">${text.search}</a></div>
</div>
</div>
<aside class="narrow-page__side" aria-label="${text.reported}">${summaryCard(listing)}</aside>
</div>
</div>`;
}
