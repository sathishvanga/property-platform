---
address: c-000008
type: question
title: "Open questions"
created: 2026-12-15
updated: 2026-12-27
status: developing
tags:
  - question
  - property-platform
related:
  - "[[Product roadmap]]"
  - "[[Roles and permissions]]"
  - "[[Agreement workflow]]"
  - "[[Rental lifecycle]]"
  - "[[Environments and deployment]]"
  - "[[Self-managed landlord workspace]]"
sources:
  - "[[Product blueprint]]"
  - "[[Foundation design]]"
  - "[[Properties and tenancies design]]"
  - "[[Agreements design]]"
  - "[[Product roadmap design]]"
  - "[[Self-managing landlords design]]"
  - "[[Landlord own properties design]]"
  - "[[Local development runbook]]"
  - "[[Dev environment runbook]]"
  - "[[Public marketplace design]]"
  - "[[Product guide]]"
claim_ids:
  - clm-oq-devolved-deposits
  - clm-oq-public-listings-delivery
  - clm-oq-landlord-granted-permissions
  - clm-oq-listing-review
  - clm-oq-retention-legal
  - clm-oq-guardduty-check
  - clm-oq-local-pool
---

# Open questions

Only questions the sources leave open, or real conflicts between them.

## Business decisions the sources leave open

1. **Pilot segment.** The country is answered: UK first ([[Public marketplace design]]). Who the first customers are is still open. Listed in the [[Product blueprint]] (section 17) and in the [[Product roadmap design]] as before go-live.
2. **Product name, brand and domain.** Same sources.
3. **Public listings delivery. Answered:** a separate server-rendered site ([[Public marketplace design]]). It was open in the [[Properties and tenancies design]]; moved into sub-project 5 by the [[Product roadmap design]]. 
4. **Online rent collection. Answered for now:** the platform records payments and does not collect or hold money ([[Product roadmap design]]). A payment provider is still needed for billing (sub-project 11).
5. **Identity verification provider** (sub-project 10) and **pricing and support model** (sub-project 11), per the roadmap.
6. **E-signature.** The blueprint asks whether it is deferred or offered alongside re-upload; the roadmap proposes deferral to sub-project 10.

## Agreement questions

7. **Retention periods.** The [[Agreements design]] proposes 6 years after tenancy end for completed agreements and 180 days for cancelled ones, approved subject to legal advice before go-live.
8. **File formats and size.** Resolved in the Agreements spec (PDF or DOCX unsigned, PDF, JPEG or PNG signed, 20 MiB), though section 7 still labels them "Proposal, to confirm".
9. **Malware scanning details.** Tag names, eu-west-2 availability and pricing of GuardDuty Malware Protection for S3 "must be checked against AWS documentation during planning" ([[Agreements design]]).
10. **Landlord approval of every agreement.** The blueprint lists this as a decision to confirm; the roadmap and Agreements spec interpret "where required" as tied to `approval_authority`. Whether that interpretation is accepted beyond the spec is not stated elsewhere.
11. **Agreements for tenancies already active** before sub-project 4 are out of scope; a later "upload executed agreement for records" action "can be added" ([[Agreements design]]).

## Spec departures from the blueprint

12. **Landlord-granted agency permissions and withdrawal.** The blueprint requires agency access based on landlord-granted permissions that landlords can review or withdraw, and staff permissions split by area. The [[Self-managing landlords design]] and [[Landlord own properties design]] defer these; today agency roles have agency-wide access and landlords get read-only transparency.
13. **Listing review.** The blueprint's listing workflow says the listing "is reviewed and published". The [[Landlord own properties design]] publishes landlord listings straight away with no agency approval. **Answered:** operators review listings after publication, when they are reported ([[Public marketplace design]]).
14. **Viewings before applications.** Blueprint lifecycle step 2 and phase 2 put viewings before applications and before agreements; the first roadmap deferred them. **Closed:** viewings are built.
15. **Technology stack.** The blueprint suggests Next.js, NestJS and React Native; the project keeps FastAPI and React with Vite. The roadmap calls the blueprint's choices suggestions, so this is a recorded departure rather than an open question.

## Conflicts between project sources

16. **Local Cognito pool.** The [[Foundation design]] says local development uses a dedicated local-dev pool; the [[Local development runbook]] says there is no separate local-dev pool and the dev pool is shared with the deployed site.
17. **`require_resource`.** The [[Foundation design]] says the Foundation provides it as an extension point; the [[Properties and tenancies design]] says it was described but not built until sub-project 2.
18. **Owner staff permissions.** The [[Self-managing landlords design]] body grants `owner_landlord` `staff.view`, a restricted `staff.invite` and a Team page; its own banner, and the [[Dev environment runbook]], say owners have no staff permissions and no Team page.
19. **Owner navigation.** The self-managing spec lists People and Co-owners; the runbook lists People as "coming soon" and no Co-owners item.
20. **Roadmap status labels.** The roadmap table marks sub-projects 3 and 4 as "Draft spec", while both specs say approved 2026-12-13. **Closed:** the roadmap version of 2026-12-24 marks both as built.

## Added 2026-12-27

21. **Deposit rules outside England.** Only England's cap is enforced. Scotland, Wales and Northern Ireland need legal confirmation before launch ([[Public marketplace design]], section 13).
22. **Postcode data licence.** The exact ONS attribution wording, and the terms for Northern Ireland postcodes ([[Public marketplace design]], section 13).
23. **Support contact** for advertisers whose listing is taken down ([[Public marketplace design]], section 13).
24. **Two-factor sign-in.** The blueprint asks for it for privileged users; the owner decided against it on 2026-12-16. Worth confirming again before launch.
