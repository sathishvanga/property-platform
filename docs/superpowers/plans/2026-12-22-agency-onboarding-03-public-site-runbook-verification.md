# Agency onboarding, People and the operator console (Sub-project 12) Implementation Plan - Part 03: Public site, path routing, runbooks and verification

> **For the builder:** work through the tasks in order, one commit per task. Steps use checkbox (`- [ ]`) syntax for tracking. No process skill is needed or expected for this plan: build, review and test directly.

**Goal:** The public pages `/for-letting-agents` and `/terms` and "About this agent" on a listing; the two new paths routed to the public site; runbooks that onboard agencies through the app and never by command; the whole change verified against the spec.

**Architecture:** P-1 adds two static pages and one block to the public site (Next.js route handlers that return HTML strings, no client script, as the existing pages). I-1 adds the two paths to the one list the CDK stacks route from; it is code and tests only, nothing is deployed. R-1 writes the runbooks from the code as built. V-1 runs every gate on the finished branch and checks the spec line by line.

**Tech Stack:** See `2026-12-22-agency-onboarding-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-22-agency-onboarding-people-design.md` (D1 to D44; sections 9.11, 10, 12 and 15). The overview's Global Constraints and Shared contracts apply to every task here. Every shell that runs `npm` first runs `export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"`.

---

### Task P-1: Public site - "For letting agents", "Terms of use" and "About this agent"

**Files:**

- Create: `public-site/src/content/terms.ts`, `public-site/src/views/agents.ts`, `public-site/src/views/terms.ts`, `public-site/src/app/for-letting-agents/route.ts`, `public-site/src/app/terms/route.ts`
- Modify: `public-site/src/lib/pages.ts`, `public-site/src/lib/sitemap.ts`, `public-site/src/views/layout.ts`, `public-site/src/views/listing.ts`, `public-site/tests/pages.test.ts`, `public-site/tests/http/site.test.ts`, `public-site/tests/fake-api.ts`

**Interfaces:**

- Consumes: `MarketplaceListingOut.advertiser` (B-2: `is_agent`, `redress_scheme`, `redress_number`, `cmp_state`, `cmp_scheme`, `cmp_number`, `fees_url`; null on an older API) from the types regenerated in B-10; `cfg.appUrl`.
- Produces: `agentsPage()`, `termsPage()` in `lib/pages.ts`; `TERMS_VERSION`; the footer links on every public page; the two pages in the sitemap and allowed in robots.

- [ ] **Step 1: Write the failing tests**

In `public-site/tests/fake-api.ts` add to `LISTING`, after `apply_path`:

```ts
  advertiser: {
    is_agent: true,
    redress_scheme: "tpo",
    redress_number: "T01234",
    cmp_state: "member",
    cmp_scheme: "propertymark",
    cmp_number: "",
    fees_url: "https://prime.example.test/fees",
  },
```

In `public-site/tests/pages.test.ts` import `GET as agentsRoute` from `@/app/for-letting-agents/route`, `GET as termsRoute` from `@/app/terms/route` and `TERMS_VERSION` from `@/content/terms`, and add:

```ts
describe("pages for agents", () => {
  test("/for-letting-agents explains the offer and links to sign-up in the app", async () => {
    const r = agentsRoute();
    const body = await r.text();
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("public, max-age=60");
    noScriptsOrCookies(r, body);
    expect(body).toContain("<title>For letting agents | Property Platform</title>");
    expect(body).toContain(`<link rel="canonical" href="${SITE}/for-letting-agents">`);
    expect(body).toContain("<h1>Run your lettings in one place</h1>");
    expect(body).toContain("Set up your agency in about two minutes.");
    expect(body).toContain("We look at each new agency once before its first listing goes live.");
    expect(body).toContain("Your landlords and tenants get their own sign-in");
    expect(body).toContain('<a class="button" href="https://app.example.com/start-agency">Set up your agency</a>');
    expect(api.seen).toEqual([]); // a static page: no API call
  });

  test("/terms shows the version and says when it is a draft", async () => {
    const r = termsRoute();
    const body = await r.text();
    expect(r.status).toBe(200);
    noScriptsOrCookies(r, body);
    expect(body).toContain("<title>Terms of use | Property Platform</title>");
    expect(body).toContain("<h1>Terms of use</h1>");
    expect(body).toContain(`<p class="muted">Version ${TERMS_VERSION}</p>`);
    expect(body.includes("This is a draft.")).toBe(TERMS_VERSION.endsWith("-draft"));
    expect(body).toContain("does not hold or move money");
  });

  test("every public page links to the page for agents and the terms", async () => {
    api.on("GET", paths.search, { status: 200, body: searchOut([CARD]) });
    const body = await (await searchRoute(req("/to-rent"))).text();
    expect(body).toContain('<a href="/for-letting-agents">For letting agents</a>');
    expect(body).toContain('<a href="/terms">Terms of use</a>');
  });
});

describe("about this agent", () => {
  const page = async (advertiser: unknown) => {
    api.on("GET", paths.listing(LISTING.slug), { status: 200, body: { ...LISTING, advertiser } });
    return (await listingRoute(req(`/property/${LISTING.slug}`), params({ slug: LISTING.slug }))).text();
  };

  test("an agent's stated details are shown as stated, with the platform's disclaimer", async () => {
    const body = await page(LISTING.advertiser);
    expect(body).toContain("<h2>About this agent</h2>");
    expect(body).toContain("These details are as stated by the agent. Property Platform has not checked them.");
    expect(body).toContain("<li>Redress scheme: The Property Ombudsman, membership number T01234</li>");
    expect(body).toContain("<li>Client money protection: Propertymark</li>");
    expect(body).toContain('<li>Fees: <a href="https://prime.example.test/fees" rel="nofollow noopener noreferrer">See the agent&#39;s fees</a></li>');
  });

  test("what is not recorded says so, and a non-web link is never rendered", async () => {
    const body = await page({ is_agent: true, redress_scheme: null, redress_number: "", cmp_state: "not_recorded", cmp_scheme: null, cmp_number: "", fees_url: "javascript:alert(1)" });
    expect(body).toContain("<li>Redress scheme: Not recorded</li>");
    expect(body).toContain("<li>Client money protection: Not recorded</li>");
    expect(body).toContain("<li>Fees: Not recorded</li>");
    expect(body).not.toContain("javascript:");
    const none = await page({ ...LISTING.advertiser, cmp_state: "no_client_money", cmp_scheme: null });
    expect(none).toContain("<li>The agent states that it does not hold client money</li>");
  });

  test("a private landlord, or an API that sends no advertiser, has no such block", async () => {
    expect(await page({ ...LISTING.advertiser, is_agent: false })).not.toContain("About this agent");
    expect(await page(null)).not.toContain("About this agent");
    expect(await page(undefined)).not.toContain("About this agent");
  });
});
```

(**Confirm** how `escapeHtml` writes an apostrophe (`&#39;` or `&#x27;`) and use that in the fees assertion.)

In the existing test "the sitemap lists the search, area and listing pages from two API calls" add `"/for-letting-agents"` and `"/terms"` to the list of paths expected as `<url><loc>...</loc></url>`. Replace the expected text of "robots allows the public pages only" with:

```ts
      `User-agent: *\nAllow: /to-rent\nAllow: /property/\nAllow: /for-letting-agents\nAllow: /terms\nDisallow: /property/*/report\nDisallow: /\n\nSitemap: ${SITE}/sitemap.xml\n`,
```

In `public-site/tests/http/site.test.ts` add `["/for-letting-agents", 200]` and `["/terms", 200]` to the `pages` list of "every page type answers the right status with no scripts and no cookies".

- [ ] **Step 2: Run them and see them fail**

Run (from `public-site/`): `npx vitest run tests/pages.test.ts`
Expected: FAIL (the two route modules do not exist).

- [ ] **Step 3: Write the code**

Create `public-site/src/content/terms.ts`:

```ts
/**
 * The terms of use an agency agrees to when it signs up (spec 12, D5).
 *
 * The text is the owner's to supply. What is here is a short plain draft, and the page says so
 * while the version ends in "-draft". When the final text replaces it, change TERMS_VERSION here
 * and PP_TERMS_VERSION for the API to the same value (runbook, release checks).
 */
export const TERMS_VERSION = "2026-12-draft";

export const TERMS: { heading: string; paragraphs: string[] }[] = [
  {
    heading: "What Property Platform is",
    paragraphs: [
      "Property Platform is software for letting agents and landlords to run lettings: properties, listings, applications, tenancies, rent records, repairs and messages.",
    ],
  },
  {
    heading: "Your agency and your people",
    paragraphs: [
      "You decide who you invite to your agency and what role they have, and you are responsible for what they do in it. Keep your sign-in details to yourself.",
    ],
  },
  {
    heading: "What you put on the platform",
    paragraphs: [
      "You must have the right to use the information and photographs you add, and they must be accurate.",
      "The details you give about your redress scheme, your client money protection and your fees are shown on your listings as stated by you. We do not check them.",
    ],
  },
  {
    heading: "Advertising",
    paragraphs: [
      "We look at each new agency once before its first listing is made public. We may refuse or withdraw advertising, or suspend a workspace, and we tell you why when we do.",
    ],
  },
  {
    heading: "What the platform does not do",
    paragraphs: [
      "The platform does not hold or move money, does not supply or check tenancy agreements or other documents, and does not give advice.",
    ],
  },
  {
    heading: "Changes to these terms",
    paragraphs: ["When these terms change, the new version is shown on this page with its version name."],
  },
];
```

Create `public-site/src/views/terms.ts`:

```ts
import { TERMS, TERMS_VERSION } from "@/content/terms";
import { html, type Html } from "./html";

export function termsBody(): Html {
  return html`<article>
<h1>Terms of use</h1>
<p class="muted">Version ${TERMS_VERSION}</p>
${TERMS_VERSION.endsWith("-draft") ? html`<p class="notice">This is a draft. The final terms will replace it before the service opens to agencies.</p>` : ""}
${TERMS.map((section) => html`<h2>${section.heading}</h2>${section.paragraphs.map((p) => html`<p>${p}</p>`)}`)}
</article>`;
}
```

Create `public-site/src/views/agents.ts`:

```ts
import type { SiteConfig } from "@/config";
import { html, type Html } from "./html";

export const AGENTS_TITLE = "For letting agents";
export const AGENTS_DESCRIPTION = "Set up your letting agency on Property Platform in about two minutes and run your lettings in one place.";

export function agentsBody(cfg: SiteConfig): Html {
  return html`<article>
<h1>Run your lettings in one place</h1>
<p>Set up your agency in about two minutes. You can invite your team, add landlords and properties and create tenancies straight away.</p>
<p>Advertise your properties on Property Platform. We look at each new agency once before its first listing goes live.</p>
<p>Your landlords and tenants get their own sign-in to see their tenancy, rent record, repairs and messages.</p>
<p class="actions"><a class="button" href="${cfg.appUrl}/start-agency">Set up your agency</a></p>
</article>`;
}
```

**Edit `public-site/src/lib/pages.ts`.** Import `agentsBody`, `AGENTS_DESCRIPTION`, `AGENTS_TITLE` and `termsBody`, and add above `sitemap`:

```ts
/** Two static pages: no API call, so they answer even when the API is down. */
export function agentsPage(cfg: SiteConfig = config()): Response {
  return htmlResponse(page(cfg, { title: AGENTS_TITLE, description: AGENTS_DESCRIPTION, canonicalPath: "/for-letting-agents" }, agentsBody(cfg)));
}

export function termsPage(cfg: SiteConfig = config()): Response {
  return htmlResponse(
    page(cfg, { title: "Terms of use", description: "The terms of use for letting agents on Property Platform.", canonicalPath: "/terms" }, termsBody()),
  );
}
```

(**Confirm** that `htmlResponse(doc)` with no status gives 200 and the `public, max-age=60` cache header the listing page gets; if the default differs, pass what the listing page passes.)

Create `public-site/src/app/for-letting-agents/route.ts`:

```ts
import { agentsPage } from "@/lib/pages";

export const dynamic = "force-dynamic";

export function GET(): Response {
  return agentsPage();
}
```

and `public-site/src/app/terms/route.ts` the same with `termsPage`.

**Edit `public-site/src/lib/sitemap.ts`.** In `sitemapXml` start the list with `[{ path: "/to-rent" }, { path: "/for-letting-agents" }, { path: "/terms" }]`. In `robotsTxt` add `"Allow: /for-letting-agents",` and `"Allow: /terms",` after `"Allow: /property/",`, and change the comment above it to say which pages are open.

**Edit `public-site/src/views/layout.ts`.** In the `<footer>`, above the attribution paragraph, add:

```ts
<p><a href="/for-letting-agents">For letting agents</a> &middot; <a href="/terms">Terms of use</a></p>
```

**Edit `public-site/src/views/listing.ts`.** Add above `listingBody`:

```ts
const REDRESS: Record<string, string> = { tpo: "The Property Ombudsman", property_redress: "Property Redress", other: "Another scheme" };
const CMP: Record<string, string> = {
  client_money_protect: "Client Money Protect",
  money_shield: "Money Shield",
  propertymark: "Propertymark",
  rics: "RICS",
  safeagent: "Safeagent",
  ukala: "UKALA",
  other: "Another scheme",
};
const withNumber = (name: string, number: string) => (number ? `${name}, membership number ${number}` : name);

type Advertiser = NonNullable<Listing["advertiser"]>;

/** What the agent states about itself (spec 12, D29, 9.11). Shown as stated; never as checked. */
function aboutAgent(a: Advertiser | null | undefined): Html | "" {
  if (!a || !a.is_agent) return "";
  const redress = a.redress_scheme ? withNumber(REDRESS[a.redress_scheme] ?? "Another scheme", a.redress_number) : "Not recorded";
  const money =
    a.cmp_state === "no_client_money"
      ? "The agent states that it does not hold client money"
      : `Client money protection: ${a.cmp_state === "member" && a.cmp_scheme ? withNumber(CMP[a.cmp_scheme] ?? "Another scheme", a.cmp_number) : "Not recorded"}`;
  // Only a web address is ever made a link.
  const fees = /^https:\/\//i.test(a.fees_url)
    ? html`<a href="${a.fees_url}" rel="nofollow noopener noreferrer">See the agent's fees</a>`
    : "Not recorded";
  return html`<section aria-labelledby="about-agent">
<h2 id="about-agent">About this agent</h2>
<p class="muted">These details are as stated by the agent. Property Platform has not checked them.</p>
<ul><li>Redress scheme: ${redress}</li><li>${money}</li><li>Fees: ${fees}</li></ul>
</section>`;
}
```

and in the template, directly under the line `<p class="muted">Listed by ${listing.advertiser_label}</p>`, add `${aboutAgent(listing.advertiser)}`. (**Confirm** the name of the listing type this file already imports and use it for `Listing`; if the file names it differently, alias it.)

- [ ] **Step 4: Run the tests and the gate**

Run (from `public-site/`): `npx vitest run tests/pages.test.ts`, then `npm run lint && npm run typecheck && npm run build && npm test`.
Expected: all pass (the HTTP test needs the build).

- [ ] **Step 5: Commit**

```bash
git add public-site
git commit -m "feat(site): pages for letting agents and the terms, and what an agent states on its listings" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task I-1: Route the two new public paths to the site (code and tests only)

**Files:**

- Modify: `infra/pp_infra/app_service.py`, `infra/tests/test_app_service.py`, `infra/tests/test_web.py`

**Interfaces:**

- Consumes: `SITE_PATHS`, from which both the load balancer rules (`app_service.py`) and the CloudFront behaviours (`web.py`) are built.
- Produces: `/for-letting-agents` and `/terms` served by the public site in AWS. Nothing is deployed by this task; the owner deploys as usual.

- [ ] **Step 1: Change the tests first**

In `infra/tests/test_app_service.py::test_site_paths_go_to_the_site_before_the_api_rule`: the priorities become `[5, 6, 7, 10]`, the loop runs over `(5, 6, 7)`, and the expected list is:

```python
    assert paths == [
        "/to-rent*",
        "/property/*",
        "/sitemap.xml",
        "/robots.txt",
        "/for-letting-agents",
        "/terms",
    ]
```

In `infra/tests/test_web.py`, in the test that walks the site paths: add `"/for-letting-agents"` and `"/terms"` to the tuple in the `for path in (...)` line and to the sorted list of every path pattern.

Run (from `infra/`): `uv run pytest -q tests/test_app_service.py tests/test_web.py`
Expected: FAIL (two priorities, four paths).

- [ ] **Step 2: Add the paths**

In `infra/pp_infra/app_service.py` replace the `SITE_PATHS` line and its comment with:

```python
# Paths CloudFront and the load balancer send to the public site (spec 5a, section 9; spec 12,
# section 9.11). One listener rule per tuple: a rule allows at most five condition values in
# total, and the origin header is one of them. Priorities 5, 6, 7... stay below the API rule (10).
SITE_PATHS = (
    ("/to-rent*", "/property/*"),
    ("/sitemap.xml", "/robots.txt"),
    ("/for-letting-agents", "/terms"),
)
```

`web.py` needs no edit: it builds one behaviour per path from the same tuple, `GET` and `HEAD` only for these two.

- [ ] **Step 3: Run the gate**

Run (from `infra/`): `uv run pytest -q`
Expected: all pass. If a snapshot or a count of listener rules or cache behaviours is asserted elsewhere, it grows by one rule and two behaviours; update the number, not the assertion's meaning.

- [ ] **Step 4: Commit**

```bash
git add infra
git commit -m "feat(infra): send the pages for agents and the terms to the public site" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task R-1: Runbooks - onboarding through the app, the operator console, and the local check

**Files:**

- Modify: `docs/runbooks/dev-setup.md`, `docs/runbooks/local-dev.md`

**Interfaces:**

- Consumes: the product as built in parts 01 and 02 (names of settings, commands, screens and buttons).
- Produces: section 22 of `dev-setup.md`; the section "Trying agency sign-up, People and the operator console locally" of `local-dev.md`; every instruction that onboarded an agency by command rewritten.

- [ ] **Step 1: Remove onboarding by command from the runbooks**

Run `grep -n "seed-agency" docs/runbooks/*.md`. For each place:

- In `dev-setup.md`, section 4 "Seed the first agency admin" (it runs `seed-agency` as an ECS task) is retitled "4. The first agency" and its body is replaced by this text; the task-override command block is deleted, and any link to the old heading is updated:

```markdown
Agencies are not created by command. An agency signs itself up at `/start-agency` (linked from the public page
`/for-letting-agents` and from the screen a signed-in person with no access sees), or an operator creates one for
someone in the operator console (**Agencies**, **Create an agency**). Both leave the agency "Waiting to advertise"
until an operator approves it. See section 22.

The command `seed-agency` is a local development seed only: it refuses to run unless `PP_ENV=local`
("seed-agency is a local development seed: it runs only with PP_ENV=local", exit code 2).
```

- Keep `grant-operator` exactly where it is, with this sentence added above the command: "This command is needed once, for the very first operator, who has nobody to add them. Every later operator is added and removed in the console (**Operators**)."
- In `local-dev.md`, the first-run step that seeds "Demo Agency" stays (it is the local seed), with the sentence added: "Locally this is a shortcut. To try the real sign-up, follow 'Trying agency sign-up, People and the operator console locally' below."
- The paragraph in `dev-setup.md` about a lost invite email ("re-running `seed-agency` does not resend it") becomes: "If an invite email is lost, resend it from **People** (the agency's admin) or from **Accounts** in the operator console."

- [ ] **Step 2: Write section 22 of `dev-setup.md`**

Insert before `## Cost control (dev)`, and add a line at the end of section 21 pointing to it ("Sub-project 12 is in section 22."):

```markdown
## 22. Agency onboarding, People and the operator console (sub-project 12)

What changes: migration `0024` adds to `agencies` a status (`active`, `suspended`), an advertising status (`waiting`,
`approved`, `refused`) with its note, the contact and office fields, the details an agency states about itself (redress
scheme, client money protection, fees link), the accepted terms version and time, and when "Get started" was hidden.
Existing workspaces are set to `active` and `approved`. It adds `users.last_login_at`, `memberships.invite_sent_at` and
`status_changed_at`, `platform_operators.granted_by_user_id`, the table `operator_actions` (no row-level security; the
runtime role cannot read it directly) and the view-like table `marketplace_advertisers` that the public search reads.
Permissions 50 `people.manage` (admins, staff, workspace owners) and 51 to 55 for the operator (`platform.workspaces.view`,
`platform.workspaces.manage`, `platform.operators.manage`, `platform.activity.view`, `platform.accounts.lookup`) are
added, and `workspace.manage` is also given to agency admins. Seven settings with defaults: `PP_TERMS_VERSION`
(`2026-12-draft`), `PP_SUPPORT_EMAIL` (empty), `PP_INVITE_VALID_DAYS` (7), `PP_INVITE_DAILY_CAP` (200),
`PP_INVITE_RESEND_GAP_MINUTES` (10), `PP_RATE_LIMIT_AGENCY_CREATE_PER_MINUTE` (5) and
`PP_RATE_LIMIT_ACCOUNT_LOOKUP_PER_MINUTE` (10). Two public paths, `/for-letting-agents` and `/terms`, are routed to the
public site (one more listener rule and two more CloudFront behaviours). The platform records what an agency states
about itself and shows it as stated; it does not check it.

- **Sign-up:** a signed-in person opens `/start-agency`, fills in the agency's names, contact details and, if they
  wish, its scheme details, agrees to the terms and chooses **Create agency**. They are its admin at once and can
  invite the team, add landlords and properties and create tenancies. Its listings cannot be published until an
  operator approves it. One account can create at most three agencies.
- **Advertising:** every new agency, and every self-managed workspace that advertises under a name other than
  "Private landlord", waits for an operator. Changing the name shown on listings after approval sends it back to
  waiting, and its listings leave the public site until it is approved again.
- **People:** one area, `/people`, with the tabs Team, Landlords and Tenants. Invites last 7 days, can be resent after
  10 minutes and cancelled; access can be removed and restored; an admin can make a member admin or staff. A person
  who has signed in before gets the platform's own invite email with the link `/join`; a person who never has gets the
  identity provider's email with a temporary password. A workspace can send 200 invites in 24 hours.
- **Operator console** (`/operator`): **Overview** (counts), **Agencies** (list, search by name or an admin's exact
  email, the workspace page with what the agency stated, its admins, counts and public listings), **Reports** and
  **Listings** (unchanged), **Accounts** (look up one exact email to see why a person cannot get in; every lookup is
  recorded), **Activity** (what operators did) and **Operators**. Approve, refuse, suspend, reinstate, invite an admin
  and create an agency each need a reason of at least 10 characters. A refusal's and a suspension's reason is read by
  the agency's admins; write it for them and put no personal details in it.
- **Suspension:** the workspace's people can sign in and read, but every change is refused ("This workspace is
  suspended..."), its listings leave the public site at once and its reminder emails stop. Reinstating restores all
  three.
- **A lost admin:** in the console open the agency and choose **Invite an admin**. The agency's other admins, if any,
  are emailed that the platform did this.

What an operator cannot do: open a workspace's properties, tenancies, rent, messages or documents; sign in as someone;
change a role inside a workspace other than adding an admin; delete a workspace.

Release checks, before this reaches people outside the team:

1. **Terms.** The page `/terms` ships a short draft and says so. The owner supplies the final text: replace
   `public-site/src/content/terms.ts`, give `TERMS_VERSION` a name without `-draft`, and set `PP_TERMS_VERSION` for the
   API to the same value. Agencies that signed up before then have accepted the draft version, which is on their row.
2. **Support address.** Set `PP_SUPPORT_EMAIL` for the API to the address the owner chooses. Until then the app says
   "Contact support." without saying how.
3. **Invite days.** `PP_INVITE_VALID_DAYS` must equal the identity provider's temporary password validity (7 days in
   `infra/pp_infra/auth.py`). The app's screens and the invite email say "7 days"; change all three together or not at
   all.
4. **First operator.** At least one operator exists (`list-operators`). If none, grant the first with `grant-operator`
   (section 12); add the others in the console.
5. **Existing workspaces.** After the migration, **Agencies** shows every existing workspace as "Can advertise". Open
   any that should not be and refuse or suspend it with a reason.

Rolling back: deploy the previous images, then run the migration down to `0023`. The down migration drops the new
columns, tables, functions and permissions; agencies created by sign-up remain as ordinary agencies, and the record of
who accepted which terms, the advertising decisions and the operator actions are lost. Take a database snapshot first.
```

(Section 12 of `dev-setup.md` holds the operator commands; `infra/pp_infra/auth.py` sets `temp_password_validity` to 7 days.)

- [ ] **Step 3: Write the local check in `local-dev.md`**

Insert before `## Using the dev S3 bucket from your laptop`:

```markdown
## Trying agency sign-up, People and the operator console locally

A new agency signs itself up, is approved by an operator, invites its team and a landlord, and is suspended and
reinstated. This is the live check for sub-project 12; agents do not run it. It needs nothing from AWS beyond what
signing in locally already needs. With the local settings the platform's own emails are not sent: the API log records
each one by its type ("email not sent (log sender)", `docker compose logs -f api`), which is how this check sees
them. The invite to a person who has never signed in comes from the same identity provider your local sign-in uses.

You need two accounts you can sign in with locally: **A** (the new agency's admin; it must not already have an agency)
and **B** (the operator). A third, **C**, that has signed in at least once, plays the invited member of staff.

1. Make B an operator, once: `docker compose run --rm migrate python -m app.cli grant-operator <B's email> --by "<your name>"`.
   This is the only command in this check, and it is only for the first operator.
2. Signed out, open `http://localhost:3000/for-letting-agents` (the public site) and choose **Set up your agency**. You
   are sent to sign in and come back to **Set up your letting agency**. Sign in as A.
3. Try the form's refusals first: choose **Create agency** with nothing filled in (each required field says what is
   missing and the terms box says "You must agree to the terms to continue"), then a one-letter agency name. Open the
   **terms of use** link: the page shows "Version 2026-12-draft" and says it is a draft.
4. Fill in the names, contact email, phone and office postcode, leave the scheme details empty, tick the terms and
   choose **Create agency**. You land on Home with "Your agency is ready". Home shows "**Waiting for review.** Your
   agency can be used now..." with **Complete your agency details**, and **Get started** with "0 of 6 done". The API
   log records an email of type `agency.welcome`.
5. Add a property, then open **Listings** and try to publish a listing for it: it is refused with "Your agency is
   waiting for review..." and the Listings page shows the same notice. The **Get started** card now reads "1 of 6 done".
6. Open **Agency settings**, record a redress scheme, client money protection and a fees link, and **Save changes**.
   Back on Home, "Complete your agency details" reads "Done".
7. In a private window sign in as B. You land on **Overview** in the operator console: "Waiting to advertise - 1".
   Open it, open the agency: the details, "As stated by the agent" with "The platform has not checked these.", A as its
   admin, counts, no public listings, no history. Choose **Refuse**, read the warning that the admins will read the
   reason, and give one. The toast reads "Done. 1 email sent." and the API log records the type `advertising.refused`.
8. As A, reload Home: "**Your agency cannot advertise yet.** Reason: ..." with your reason. Choose **Ask for another
   review**: the notice returns to "Waiting for review."
9. As B, **Approve advertising** with a reason. As A, publish the listing: it works, and the listing appears on
   `http://localhost:3000/to-rent` with "About this agent" and the line "These details are as stated by the agent.
   Property Platform has not checked them."
10. As A, open **People**. On **Team** choose **Invite**, pick **Staff** (read the explanation under each role), and
    invite C. The row reads "Invited" with "Invited {today} - expires {in 7 days}". The API log records an email of
    type `access.invite` (the real email names nobody and carries the link `/join`). **Resend invite** at once is
    refused ("...in the last 10 minutes...").
11. As C, open `http://localhost:5173/join` (the link the email would carry): you sign in, the invite is accepted and
    Home says you have a new role. As A,
    the row reads "Active". Choose **Make admin**, confirm, then **Make staff**, then **Remove access**; filter State
    by "Access removed" and **Restore access** (C is invited again).
12. On **Landlords** choose **Invite**, untick **Send the invite now** and add a landlord: the row reads "Not
    invited". Open the person: the **Access** card has **Send invite** and **Remove**, and **Access history** lists
    what you did. The **Tenants** tab says tenants are invited when their tenancy is made active.
13. As A, change **Name shown on listings** in Agency settings: you are asked "Change the name on your listings?".
    Confirm: the listing leaves `/to-rent` and Home says "Waiting for review." As B, the agency is back under
    "Waiting to advertise", and if another workspace uses the same name the page warns you. Approve it.
14. As B, **Suspend** the agency with a reason. As A, every page shows "**This workspace is suspended.** You can read
    your records but cannot change anything." with the reason; saving anything is refused; the listing is off
    `/to-rent`. As C (if active), the banner shows without the reason. As B, **Reinstate**: all three are restored.
15. As B, open **Accounts**, look up C's exact email: the account, when it last signed in and its workspaces with
    their states. Look up an address nobody uses: "No account uses this email." Open **Activity**: every action you
    took is listed, newest first, with its reason, and the two lookups read "Account looked up". Open **Operators**:
    B is listed as granted by the command line, with no **Remove** on your own row.
16. As B, **Agencies**, **Create an agency**: give the names, a new admin's name and email and a reason. The agency
    opens "Waiting", with the admin "Invited".
17. As A, on **Profile**, **Your workspaces** lists the agency as "Current" with **Leave**. As the only admin, leaving
    is refused with the reason. Sign in as a person with no access at all: the first screen offers **Set up a letting
    agency** and **Manage my own properties**.
18. Confirm the command is closed: `docker compose run --rm -e PP_ENV=dev migrate python -m app.cli seed-agency --name X --admin-email x@example.com --admin-name X`
    prints "seed-agency is a local development seed: it runs only with PP_ENV=local" and exits with code 2.
```

- [ ] **Step 4: Check the names against the code**

Every setting, command, path, screen title, button and message quoted in the two sections must be the one in the code as built. Run, and fix the runbook where a name differs:

```bash
grep -n "terms_version\|support_email\|invite_valid_days\|invite_daily_cap\|invite_resend_gap_minutes\|rate_limit_agency_create\|rate_limit_account_lookup" backend/app/core/config.py
grep -rn "seed-agency is a local development seed" backend/app/cli.py
grep -rn "Waiting for review\|Your agency is ready\|This workspace is suspended" frontend/src --include='*.tsx' -l
grep -n "sent\b" backend/app/core/account_email.py | head
```

(`build_email_sender` in `backend/app/core/email.py` returns the logging sender unless `PP_EMAIL_SENDER` is `ses`; it logs "email not sent (log sender)" with the email's type and nothing else, which is why the local check names types.) `send_account_emails` counts a logged email as sent, so the toast in step 7 reads "Done. 1 email sent." locally too. The refusal quoted in step 5 is the start of `WAITING_AGENCY` in `backend/app/workspaces/advertising.py`.

- [ ] **Step 5: Commit**

```bash
git add docs/runbooks
git commit -m "docs(runbook): agencies onboard through the app; the operator console; the local check" --trailer "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task V-1: Final verification

**Files:**

- Create: `backend/tests/unit/test_terms_version.py`
- Modify: only what a failing check below requires, in the file that owns the defect, each with its own commit.

**Interfaces:**

- Consumes: the finished branch.
- Produces: one cross-check test; a branch on which every gate passes and every spec line is accounted for.

- [ ] **Step 1: The terms version is the same in both places**

Create `backend/tests/unit/test_terms_version.py`:

```python
"""Spec 12, D5: the version an agency accepts is the version the public page shows."""

import re
from pathlib import Path

from app.core.config import Settings

SITE_TERMS = Path(__file__).resolve().parents[3] / "public-site" / "src" / "content" / "terms.ts"


def test_the_api_default_is_the_version_the_site_shows() -> None:
    shown = re.search(r'TERMS_VERSION = "([^"]+)"', SITE_TERMS.read_text())
    assert shown is not None
    assert Settings.model_fields["terms_version"].default == shown.group(1)
```

Run: `uv run pytest -q tests/unit/test_terms_version.py`
Expected: PASS.

- [ ] **Step 2: The wording tests**

Run: `(cd backend && uv run pytest -q tests/unit/test_onboarding_wording.py) && (cd frontend && npx vitest run src/pages/agency/onboarding-wording.test.ts)`
Expected: PASS. Then over the public site, which has no such test of its own:

```bash
grep -rniE "\b(verified|verification|compliant|compliance|accredited|regulated|vetted|certified|approved)\b" public-site/src/views/agents.ts public-site/src/views/terms.ts public-site/src/content/terms.ts public-site/src/views/listing.ts
```

Expected: no output.

- [ ] **Step 3: Backend gate, including the known flaky test**

Run (from `backend/`): `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q --deselect tests/integration/test_deps.py::test_rotated_token_is_saved_even_if_the_request_is_cancelled`, then the deselected test on its own three times.
Expected: all pass; the single test passes at least two runs of three (it is timing-dependent and is not changed by this work).

- [ ] **Step 4: Migrations go down and up again**

Run (from `backend/`, against the local database): `uv run alembic downgrade 0023 && uv run alembic upgrade head && uv run pytest -q tests/integration/test_onboarding_schema.py tests/integration/test_operator_functions.py tests/integration/test_reference_data.py`
Expected: both directions run without error and the tests pass. After the downgrade, `\df operator_*` in `psql` lists nothing and `\d agencies` has none of the new columns.

- [ ] **Step 5: Generated types are up to date**

Run the export and the two `gen:api` commands of B-10 step 5, then `git status --short`.
Expected: no change. A change means a backend schema moved after B-10: commit the regenerated files with the task that moved it.

- [ ] **Step 6: Frontend, site and infra gates**

Run: `(cd frontend && npm run lint && npm run typecheck && npm test) && (cd public-site && npm run lint && npm run typecheck && npm run build && npm test) && (cd infra && uv run pytest -q)`
Expected: all pass.

- [ ] **Step 7: House rules over the whole change**

```bash
git diff --name-only --diff-filter=d move-out...HEAD | xargs grep -n -e $'\xe2\x80\x94' -e $'\xe2\x80\x93'   # no long dashes
git diff move-out...HEAD -- backend/app | grep -nE "^\+.*(full_name|email).*metadata|metadata=.*(email|full_name|reason)"   # audit rows hold ids only
git diff move-out...HEAD -- backend/migrations | grep -nE "^\+.*GRANT .* TO app_user" | grep -i "delete"   # no DELETE for the runtime role
grep -rn "operator_actions\|platform_operators" backend/app --include='*.py' | grep -v "app/platform\|app/marketplace\|migrations\|cli.py"   # operator tables are read in one place
grep -rn "hidden_at.is_(None)" backend/app/marketplace | grep -v "public_filter"   # one public filter
```

Expected: no output from the first three; the fourth lists nothing outside the operator code; the fifth lists only the definition inside `public_filter()`. Then check by reading: every new table and every changed agency table has its policy and explicit grants in migration 0024; every operator function starts with the operator check and is `SECURITY DEFINER` with a fixed `search_path`; no operator function returns a tenancy, rent, message, document or applicant field.

- [ ] **Step 8: The spec, line by line**

Open the spec and tick each of these against the code and a test that proves it. A line with no test is a defect: write the test in the task's own test file.

| Spec | Proved by |
|---|---|
| D1 to D5, D7 (sign-up, guard rails, terms, slug) | `test_agency_signup_api.py`, `test_agency_names.py`, `test_terms_version.py`, `agency.test.tsx` |
| D6 (entry points, return paths) | `test_return_to.py`, `loginRedirect.test.ts`, `agency.test.tsx`, `pages.test.ts` |
| D8 to D13 (advertising states, publish gate, rename, public filter) | `test_advertising_gate.py`, `test_public_filter_used.py`, `test_onboarding_schema.py`, `settings.test.tsx` |
| D14 (suspension) | `test_suspension.py`, `test_suspended_workspace.py`, `layout.test.tsx` |
| D15 (Get started) | `test_getting_started_api.py`, `get-started.test.tsx` |
| D16, D17 (People, roles explained) | `test_people_list_api.py`, `people-page.test.tsx`, `labels.test.ts` |
| D18 to D24 (invites) | `test_invites.py`, `test_invite_state.py`, `people-page.test.tsx`, `agency.test.tsx` |
| D25 to D27 (remove, restore, role change, leave, permissions by row) | `test_member_actions_api.py`, the isolation matrix, `people-page.test.tsx`, `profile.test.tsx` |
| D28 (person page) | `test_people_list_api.py` (history), `access-card.test.tsx` |
| D29 (settings, "as stated") | `test_workspace_settings_api.py`, `settings.test.tsx`, `pages.test.ts` |
| D30, D31 (operator reads only through functions) | `test_operator_functions.py`, the isolation matrix's operator rows, V-1 step 7 |
| D32 to D34 (operator actions, recovery admin, create) | `test_operator_workspaces_api.py`, `test_operator_admin_api.py`, `workspaces.test.tsx` |
| D35 to D40 (Overview, Operators, Activity, Accounts, listings, last sign-in) | `test_operator_operators_api.py`, `test_operator_activity_api.py`, `test_operator_accounts_api.py`, `console.test.tsx`, `workspaces.test.tsx` |
| D41, D42 (emails after commit, support address) | `test_invites.py` (the structural test), `test_suspension.py`, `layout.test.tsx` |
| D43 (`seed-agency` local only) | `test_cli.py` |
| D44 (migration, ids) | `test_reference_data.py`, `test_onboarding_schema.py`, V-1 step 4 |
| Section 9 wording | `onboarding-wording.test.ts`, `test_onboarding_wording.py`, the screen tests' exact strings |
| Section 10 emails | `test_onboarding_wording.py` (ten templates, no names), the API tests' `outbox` assertions |
| Section 11 (erasure) | `test_people_api.py::test_erase_blanks_every_listed_field` |
| Section 13 (accessibility) | F-9 step 3, by hand |

- [ ] **Step 9: Hand over**

Write in the final message to the coordinator: the commits made; every gate's result with its numbers; each **Confirm** in the three plans and what the code turned out to say; every place the build departed from a plan and why; the release checks of section 22 that are still open (terms text, support address); and that the local check of `local-dev.md` is for a person to run. Do not merge and do not push.

---

## Self-review of the plans against the spec

Done by the planner after writing parts 00 to 03, by reading; nothing was executed.

**Placeholders.** None of the four parts leaves a step as "to be written". Where a screen is only layout, part 02 gives its contract and exact words instead of full code (the Agencies list, the workspace page, Create an agency, Operators, Activity, Accounts): the builder writes the component from the contract and the tests in the same task. The one text that is deliberately a draft is the terms of use, which is the owner's (D5), shipped marked as a draft with a release check.

**Spec and plan agree, after these changes made to the spec in the same commit as this part:**

- 7.6: the operator functions return `jsonb`; `operator_resend_invite` also refuses `too_soon`; `operator_grant` refuses `no_account`; the helper `operator_workspace_row`.
- 8.1: `MeOut.support_email`; `MemberOut.state`, `invited_at`, `invite_expires_at`; the publish refusal type `advertising-not-switched-on`; `PersonOut.history[].role` for a role change; name rules apply to every rename in both kinds of workspace; the 400 message for a self-managed workspace.
- 8.3: `created_days` is 7 or 30; `OperatorOut.granted_by` is a name or "Command line"; `AccountOut` when nothing is found; an operator-added admin leaves no agency-scoped audit row (known limit, 14).
- 9.2: the second membership number is labelled "Client money scheme membership number".
- 9.3: the refused heading for a self-managed workspace; the Hide dialog's title and second button.
- 9.4: "1 person will be sent a new invite." for one person.
- 9.5: the Access card replaces the older "Access in this agency" card.
- 9.7: Leave is on the current workspace's row and is not offered while suspended.
- 9.10: "Granted {date} by command line"; the result toast's exact form.

**Scope.** Nothing in the plans goes beyond the spec: no billing, no custom roles, no bulk import, no single sign-on, no operator notes, no impersonation, no deletion of workspaces, no new infrastructure beyond one listener rule and two behaviours. The operator additions asked for mid-task (Overview, Operators, Activity, Accounts, public listings on the workspace page) are in B-1, B-8, B-9, F-7 and F-8.

**Not settled from the code (each is a Confirm in its task):** the reminder jobs' call sites for `active_only`; the shape of the isolation matrix's helpers and expected-permission table; existing test names for the property-landlord and tenancy-activation invite paths; whether permission ids 50 to 55 and migration number 0024 are still free once the activity-timelines branch lands (D44: renumber if not); how the local stack delivers email; the erasure statement's form.
