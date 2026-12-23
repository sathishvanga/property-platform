import { SITE_NAME } from "./site";

/**
 * The terms of use an agency agrees to when it signs up (spec 12, D5), and the other words of the
 * `/terms` page. Words only: the markup is in `views/terms.ts`.
 *
 * The text is the owner's to supply. What is here is a short plain draft. While the version
 * contains the word "draft" the page says so, asks search engines not to index it and is left
 * out of the sitemap; all three end by themselves with the word. When the final text replaces
 * the draft, change TERMS_VERSION here and PP_TERMS_VERSION for the API to the same value
 * (runbook, release checks).
 */
export const TERMS_VERSION = "2026-12-draft";

export const TERMS_PAGE = {
  path: "/terms",
  title: "Terms of use",
  description: `The terms of use for letting agents on ${SITE_NAME}.`,
  /** Shown under the title while the version says the text is a draft. */
  draftNotice: "This is a draft. The final terms will replace it before the service opens to agencies.",
} as const;

export function versionLine(version: string = TERMS_VERSION): string {
  return `Version ${version}`;
}

/** A draft is a version with the word "draft" in it, anywhere and in any letter case. */
export function isDraft(version: string = TERMS_VERSION): boolean {
  return version.toLowerCase().includes("draft");
}

export const TERMS: readonly { heading: string; paragraphs: readonly string[] }[] = [
  {
    heading: `What ${SITE_NAME} is`,
    paragraphs: [
      `${SITE_NAME} is software for letting agents and landlords to run lettings: properties, listings, applications, tenancies, rent records, repairs and messages.`,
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
