---
address: c-000021
type: source
title: "Public marketplace design"
created: 2026-12-27
updated: 2026-12-27
status: developing
tags:
  - source
  - property-platform
related:
  - "[[Public listings marketplace decisions]]"
  - "[[Rental lifecycle]]"
  - "[[Roles and permissions]]"
  - "[[Product roadmap]]"
claim_ids:
  - clm-mk-uk-first
  - clm-mk-server-rendered
  - clm-mk-review-on-report
  - clm-mk-no-two-factor
source_type: document
source_key: marketplace
date_published: 2026-12-16
---

# Public marketplace design

**What it is:** the design for sub-project 5a, dated 2026-12-16. Its header says "draft for owner review"; section 2 lists the owner's decisions, and the updated [[Product roadmap design]] marks 5a as built.

## Key points

- Anyone can search every published listing without signing in; signing in is needed to apply or ask for a viewing.
- UK first. Separate server-rendered Next.js site, so search engines can index listings.
- The public site reads a separate public copy of listings that never holds a street address, full postcode or any person's name.
- Listings are reviewed after publication, when someone reports them. Operators can take down, restore or dismiss.
- Operators see public listing fields and reports only.
- No two-factor sign-in for anyone, by owner decision. This departs from the blueprint; section 7.6 lists the controls that make up for it.
- England: the deposit is capped at 5 weeks' rent, or 6 weeks' when the yearly rent is £50,000 or more.

**Changed since:** the design keeps operators to commands for granting access. The [[Product guide]] shows operators being added on screen, and new agencies needing approval before they advertise.

Feeds: [[Public listings marketplace decisions]], [[Rental lifecycle]].
