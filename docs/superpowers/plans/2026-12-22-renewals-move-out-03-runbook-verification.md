# Renewals and move-out (Sub-project 9) Implementation Plan - Part 03: Runbook and verification

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The operator knows what sub-project 9 changes, how to try it and how to roll it back; the whole change is verified against the spec.

**Architecture:** R-1 writes the runbook from the code as built; V-1 runs every gate on the finished branch, adds the wording test and checks the spec line by line.

**Tech Stack:** See `2026-12-22-renewals-move-out-00-overview.md`.

**Spec:** `docs/superpowers/specs/2026-12-22-renewals-move-out-design.md` (D1 to D24). The overview's Global Constraints and Shared contracts apply to every task here.

---

### Task R-1: Runbook: renewals and move-out release notes and the live run

Section 21 of `docs/runbooks/dev-setup.md` says what the release changes, who sees what, the jobs, erasure, the rollback and the known limits; section 20's known limits point to it. `docs/runbooks/local-dev.md` gains "Trying renewals and move-out locally", the live check (agents do not run it).

**Files:**

- Modify: `docs/runbooks/dev-setup.md`
- Modify: `docs/runbooks/local-dev.md`

**Interfaces:**

- Consumes: every earlier task (button names, messages, CLI keys and audit actions must match them; if a task changed a name while being built, use the built name and say so in the commit message).
- Produces: nothing other tasks use.

- [ ] **Step 1: Point section 20 at the new section**

Edit `docs/runbooks/dev-setup.md`:

Find:

```markdown
- **Known limits:** no deposit return or dispute workflow; certificates cannot be removed; a landlord no longer linked
```

Replace with:

```markdown
- **Known limits:** deposit returns are recorded in section 21 (sub-project 9), with no dispute workflow; certificates cannot be removed; a landlord no longer linked
```

- [ ] **Step 2: Write section 21**

Edit `docs/runbooks/dev-setup.md` (insert before "## Cost control (dev)"):

Find:

```markdown
- **Live check:** after the first deploy that includes this release, follow "Trying deposits, statements and exports
  locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## Cost control (dev)
```

Replace with:

```markdown
- **Live check:** after the first deploy that includes this release, follow "Trying deposits, statements and exports
  locally" in `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## 21. Renewals and move-out (sub-project 9)

What changes: migration `0023` adds a renewal link and an archive flag to `tenancies` (with the end reason `renewed`),
a carried-over marker to `tenancy_deposits`, and five tables with row-level security and no `DELETE` for the runtime
role: `renewal_settings`, `renewal_reminders`, `tenancy_notices`, `move_outs` and `deposit_deductions`. An insert guard
refuses new rent entries, deposits, notices, move-out records and deductions for an archived tenancy. Permissions 47
`move_out.view` (admins, staff, workspace owners, landlords, tenants), 48 `move_out.manage` (admins, staff, workspace
owners) and 49 `move_out.give_address` (tenants) are added. The notification category `tenancy` gets its own email
switch. Three settings with defaults: `MOVE_OUT_ARCHIVE_DAYS` (180), `MOVE_OUT_FORWARDING_DAYS` (365) and
`MOVE_OUT_RETENTION_YEARS` (6); no infrastructure change. The app records what happened; it never takes, holds or sends
money, supplies or checks agreements, or says whether a notice or a deduction meets any requirement.

- **Renewals:** "Start a renewal" on an active tenancy creates a new draft tenancy linked to it, with the same tenants
  and notice period. It needs its own agreement and is activated as usual. Activation ends the old tenancy the day
  before the new start with the reason "Renewed" (scheduled if that day is in the future) and copies the deposit
  record (not its files) to the new tenancy. Activation is refused while the old tenancy's deposit has deductions or a
  return date recorded: reverse the deductions and clear the return date first.
- **Reminders:** the daily job sends one reminder per fixed end date, by default 60 days before (14 to 180, set on the
  Tenancies page), to the managing side, the landlords (agency workspaces) and the tenants. None once a renewal is
  started or a last day is recorded.
- **Notices:** recording a notice sets the tenancy's end date through the normal scheduled end; withdrawing it removes
  that end while the tenancy is active. Tenants and landlords are notified.
- **Move-out:** once a last day exists, the managing side records the move-out date, keys, final meter readings, a
  note, the tenant's response to the deposit return and the return date; tenants give a forwarding address, which
  landlords never see. The latest check-out inspection is linked. Tenants keep access to an ended tenancy until it
  is archived (before this release, ending removed their access at once).
- **Deposit return:** deductions (cleaning, damage, rent, missing items, other) are recorded and reversed like
  statement deductions, capped at the deposit amount and locked once a return date is recorded. A rent deduction
  never changes the rent balance.
- **Archive:** "Archive" on an ended tenancy, or the daily job 180 days after the last day, makes it read-only and
  removes the tenant role from tenants with no other current tenancy. It cannot be undone.
- **Daily job:** two families after `rent-reminders`: `move-out` (archive, forwarding addresses blanked 365 days after
  the last day, notes and deduction text blanked 6 years after the end) and `renewal-reminders` (emails after each
  workspace commits). The JSON output gains `tenancies_archived`, `forwarding_addresses_blanked`, `move_outs_purged`,
  `renewal_reminders_sent` and `renewal_reminder_emails_failed`.
- **Audit:** `tenancy.renewal_start`, `tenancy.renewed`, `tenancy.archive`, `move_out.notice`,
  `move_out.notice_withdraw`, `move_out.save` (field names only), `move_out.forwarding`, `move_out.deduction`,
  `move_out.deduction_reverse`, `move_out.purge`, `renewal.settings`, `renewal.reminders`. None holds a note, an
  address or a description.
- **Erasure:** erasing a tenant blanks the forwarding address of every move-out record of their tenancies.
- **Downgrade:** rolling back migration `0023` deletes every notice, move-out record, deposit deduction, renewal
  setting and reminder and every tenancy notification, clears archive flags and renewal links and turns "Renewed"
  end reasons into "Other". Memberships removed by archiving are not restored. Do not roll back after real use
  without a database snapshot.
- **Known limits:** no e-signature, no payments, no deposit dispute workflow; a renewal copies tenants who have
  accounts only; one live notice per tenancy; an archived tenancy cannot be unarchived; reminders are not sent for
  periodic tenancies.
- **Live check:** after the first deploy that includes this release, follow "Trying renewals and move-out locally" in
  `docs/runbooks/local-dev.md` on `https://dev.<domain>`.

## Cost control (dev)
```

Before committing, check the downgrade sentence against B-1's `DOWNGRADE` list and the settings names against `backend/app/core/config.py` as built.

- [ ] **Step 3: Write the local check**

Edit `docs/runbooks/local-dev.md`:

Find:

```markdown
## Using the dev S3 bucket from your laptop
```

Replace with:

```markdown
## Trying renewals and move-out locally

The agency starts a renewal, records a notice on another tenancy, the tenant gives a forwarding address, the agency
records the move-out and a deduction, and archives the tenancy. This is the live check for sub-project 9; agents do
not run it.

1. Have two active tenancies with tenants and a landlord who have accounts, one with a fixed end date within 60 days
   and a deposit recorded (as in "Trying deposits, statements and exports locally").
2. Run the daily job (`python -m app.cli purge-applications`): `renewal_reminders_sent` is 1. The admin, the landlord
   and the tenant each have one notification under **Tenancy renewals and move-out**. Run it again: 0.
3. As the admin, open the first tenancy. The **Renewal** card reads "Nothing recorded yet for the end of the fixed
   term." Choose **Start a renewal**, keep the dates, change the rent and choose **Create the renewal draft**: the new
   draft opens with the same tenant and "Renews an earlier tenancy". Upload and complete its agreement, then
   **Activate**: the old tenancy shows "Ends on" the day before with the reason "Renewed", and the new one has the
   deposit record.
4. Open the second tenancy. In the **Move-out** card choose **Record a notice**, choose "The tenant", keep today, pick a
   last day next month and save: the tenancy shows "Ends on" that day. The tenant and the landlord are notified.
5. As the tenant, open **My tenancy** and choose **Give a forwarding address**: the dialog says until when it is kept.
   As the landlord, the Move-out card shows the notice but no forwarding address.
6. As the admin, choose **Edit move-out details**, record the keys and the meter readings and save. In **Deposit
   return** add a cleaning deduction, check the balance, reverse it with a reason, add it again, then record the
   tenant's response and a return date: **Add a deduction** disappears. The tenant gets "The deposit ... is recorded
   as returned".
7. Use the **End** form to end the second tenancy today (or wait for its last day), then choose **Archive** and
   confirm: the page shows "Archived" and no change buttons; the tenant no longer sees the tenancy if they have no
   other one. The Tenancies list shows it under **Show: Archived**.
8. In the audit log, `tenancy.renewal_start`, `tenancy.renewed`, `move_out.notice`, `move_out.forwarding`,
   `move_out.save`, `move_out.deduction`, `move_out.deduction_reverse` and `tenancy.archive` are listed, none with an
   address, a note or a description.

## Using the dev S3 bucket from your laptop
```

- [ ] **Step 4: Check the names against the code**

Run:

```bash
grep -rn "Start a renewal\|Create the renewal draft\|Record a notice\|Give a forwarding address\|Edit move-out details\|Add a deduction\|Archive this tenancy" frontend/src/pages/move-out | wc -l
grep -n "tenancies_archived\|forwarding_addresses_blanked\|move_outs_purged\|renewal_reminders_sent\|renewal_reminder_emails_failed" backend/app/cli.py | wc -l
grep -rhn "action=\"\(tenancy\.\(renewal_start\|renewed\|archive\)\|move_out\.\|renewal\.\)" backend/app | wc -l
```

Expected: the first count is at least 7; the second is 5; the third is at least 9 (`move_out.purge` and `renewal.reminders` go through `_audit_counts` and are not counted). Fix the runbook (not the code) where a name differs.

- [ ] **Step 5: Commit**

```bash
git add docs/runbooks/dev-setup.md docs/runbooks/local-dev.md
git commit -m "docs(runbook): renewals and move-out (sub-project 9) release notes and live check" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task V-1: Final verification

Nothing new is written here except the wording test; every check must pass before sub-project 9 is called finished. A failure goes back to the task that owns the file, with its own fix commit (never an amend).

**Files:**

- Create: `frontend/src/pages/move-out/wording.test.ts`
- Create: `backend/tests/unit/test_move_out_wording.py`

**Interfaces:** Consumes every earlier task.

- [ ] **Step 1: The wording tests**

Create `frontend/src/pages/move-out/wording.test.ts`:

```ts
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Spec 9, section 10: the app records what happened and never judges it.
const BANNED = /\b(compliant|compliance|valid|invalid|legal|lawful|statutory|deadline)\b/i;
const DIR = join(__dirname);

test("no move-out screen text judges a notice, a deposit or a deduction", () => {
  const files = readdirSync(DIR).filter((f) => /\.tsx?$/.test(f) && !f.endsWith(".test.ts") && !f.endsWith(".test.tsx"));
  expect(files.length).toBeGreaterThan(5);
  for (const file of files) {
    const strings = readFileSync(join(DIR, file), "utf8").match(/"[^"\n]*"|`[^`]*`|>[^<>{}\n]+</g) ?? [];
    for (const text of strings) expect(`${file}: ${text}`).not.toMatch(BANNED);
  }
});
```

Create `backend/tests/unit/test_move_out_wording.py`:

```python
"""Spec 9, section 10: no message, title or label judges a notice, a deposit or a deduction."""

import re
from pathlib import Path

from app.notifications.centre import TITLES

BANNED = re.compile(r"\b(compliant|compliance|valid|invalid|legal|lawful|statutory|deadline)\b", re.I)
PACKAGE = Path(__file__).resolve().parents[2] / "app" / "move_out"


def test_no_banned_word_in_move_out_strings() -> None:
    for path in PACKAGE.glob("*.py"):
        for literal in re.findall(r"\"([^\"\n]*)\"", path.read_text()):
            assert not BANNED.search(literal), f"{path.name}: {literal}"


def test_no_banned_word_in_tenancy_titles() -> None:
    for key, title in TITLES.items():
        if key.startswith("tenancy."):
            assert not BANNED.search(title), key
```

`app/move_out/*.py` docstrings use "requirement" and "record", not the banned words; if a module docstring trips the test, reword the docstring, never the test. `invalid(...)` is a helper name, not a string literal, so it is not matched.

Run: `cd backend && uv run pytest -q tests/unit/test_move_out_wording.py` and `cd frontend && npx vitest run src/pages/move-out/wording.test.ts`
Expected: PASS.

Commit:

```bash
git add frontend/src/pages/move-out/wording.test.ts backend/tests/unit/test_move_out_wording.py
git commit -m "test: no judging words in renewals and move-out text" --trailer "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 2: Backend gate, including the known flaky test**

```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run pytest -q
```

Expected: all checks clean; the whole suite passes. If `test_rotated_token_is_saved_even_if_the_request_is_cancelled` fails, run it alone three times; it passes on its own and is not part of this sub-project.

- [ ] **Step 3: Migrations go down and up again**

```bash
cd backend
uv run pytest -q tests/integration/test_migrations_roundtrip.py tests/integration/test_models_match_migrations.py
```

Expected: pass (0023 downgrades to 0022 and upgrades again; the models match the migrations).

- [ ] **Step 4: Generated types are up to date**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd backend && uv run python -m app.cli export-openapi --out ../frontend/openapi.json) && (cd frontend && npm run gen:api) && (cd public-site && npm run gen:api)
git status --porcelain frontend public-site
```

Expected: no output from `git status`.

- [ ] **Step 5: Frontend, site and infra gates**

```bash
export PATH="$HOME/.nvm/versions/node/v20.11.1/bin:$PATH"
(cd frontend && npm run lint && npm run typecheck && npm test && npm run build)
(cd public-site && npm run lint && npm run typecheck && npm test)
(cd infra && uv run ruff check . && uv run ruff format --check . && uv run mypy pp_infra && uv run pytest -q)
```

Expected: all pass (the frontend gains six test files; infra is unchanged).

- [ ] **Step 6: House rules over the whole change**

```bash
BASE=$(git log -1 --format=%H -- docs/superpowers/plans/2026-12-22-renewals-move-out-03-runbook-verification.md)
git diff --stat $BASE..HEAD | tail -1
git diff $BASE..HEAD | grep -c $'\xe2\x80\x94'
git diff $BASE..HEAD -- backend/app | grep -n "log\.\(info\|warning\|error\)\|logger\." || true
git diff $BASE..HEAD -- backend/app | grep -n "metadata=" || true
git log --format="%s%n%b" $BASE..HEAD | grep -c "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

Expected: no em dashes (`0`); no new log line that writes a note, an address, a description, a name or an amount; every new audit `metadata=` holds only ids, dates, categories, amounts, counts or field names (D20; review each line listed); the trailer count equals the number of commits since the plan commit (13 task commits, the wording test commit, plus any fix commits).

- [ ] **Step 7: The spec, line by line**

Tick each row only after finding the test that proves it (file and test name in the hand-over):

| Spec | Requirement | Task and test |
|---|---|---|
| D1, D2 | Renewal is a linked draft with the same tenants; one open renewal | B-3 `test_a_renewal_is_a_linked_draft_with_the_same_tenants`; B-1 `tenancies_one_renewal` |
| D3 | Activation ends the old tenancy the day before, reason `renewed`, scheduled or now | B-3 both activation tests |
| D4 | Deposit record carried over, files stay | B-3 `test_activating_the_renewal_ends_the_old_tenancy_and_carries_the_deposit` |
| D5, D6, D7 | Reminders: default on, 60 days, window, once per end date, recipients | B-6 `test_renewal_settings_api.py`; B-7 `test_renewal_reminders_job.py` |
| D8 | Renewal state derived, shown in plain words | B-2 `renewal_state`; F-2 `renewal.test.tsx` |
| D9 | Notice sets the scheduled end; withdraw cancels; one live; never edited | B-1 notice guards; B-4 `test_notices_api.py` |
| D10 | Move-out record with dated items, last save wins, field names audited | B-4 `test_move_out_api.py`; F-3 `move-out.test.tsx` |
| D11 | Check-out inspection linked, unshared report flagged | B-4 `test_the_check_out_inspection_is_linked`; F-3 |
| D12 | Tenants keep access until archive | B-2 updated `test_tenancies_api.py` and `test_scheduled_end.py`; `test_archive_api.py` |
| D13, D21 | Forwarding address: managing side and tenants only; blanked after 365 days and at erasure | B-4 forwarding test; B-7 job and erasure tests |
| D14, D15 | Deductions: categories, cap, reversal once, locked after return date, rent ledger untouched | B-1 guards; B-5 `test_deposit_deductions_api.py`; F-4 |
| D16 | Archive: manual or job, read-only, no unarchive, insert guard | B-1 schema tests; B-2 `test_archive_api.py`; B-7 job test |
| D17 | Permissions 47 to 49 per role | B-1 `test_reference_data.py`; B-2 isolation matrix |
| D18 | Notification category and titles, no dates or text | B-6 `test_move_out_notifications.py`; F-1 settings test |
| D19 | Retention: notes and descriptions blanked after 6 years, counts in output | B-7 `test_move_out_job.py` |
| D20 | Audit without text | B-4, B-5 audit assertions; Step 6 above |
| D22 | Screens as listed | F-1 to F-4 tests |
| 10 | No judging words; "Not recorded" | V-1 Step 1; F-3 and F-4 "Not recorded" assertions |
| 9 | Isolation: every new endpoint in the matrix | B-2 to B-6 matrix rows |

- [ ] **Step 8: Hand over**

Report the commits, the test counts, any row of Step 7 that needed a fix commit, and that the live run ("Trying renewals and move-out locally" on dev) is left to the owner. Do not push, merge or deploy.
