/**
 * The words of the page for letting agents (spec 12, section 9.11). Words only: the markup is in
 * `views/agents.ts`, so the page can be restyled without touching its text.
 */
export const AGENTS_PAGE = {
  path: "/for-letting-agents",
  title: "For letting agents",
  description: "Set up your letting agency on Property Platform in about two minutes and run your lettings in one place.",
  heading: "Run your lettings in one place",
  paragraphs: [
    "Set up your agency in about two minutes. You can invite your team, add landlords and properties and create tenancies straight away.",
    "Advertise your properties on Property Platform. We look at each new agency once before its first listing goes live.",
    "Your landlords and tenants get their own sign-in to see their tenancy, rent record, repairs and messages.",
  ],
  /** The button goes to this path in the app, which asks a visitor to sign in first. */
  action: { label: "Set up your agency", appPath: "/start-agency" },
} as const;
