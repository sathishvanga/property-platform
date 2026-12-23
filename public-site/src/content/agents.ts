import { SITE_TAGLINE } from "./site";

/**
 * The words of the page for letting agents and landlords (spec 12, section 9.11). Words only:
 * the markup is in `views/agents.ts`, so the page can be restyled without touching its text.
 */
export const AGENTS_PAGE = {
  path: "/for-letting-agents",
  title: "For letting agents and landlords",
  description: "Advertise homes to rent and run viewings, applications, agreements and tenancies from one place.",
  heading: "Advertise a home. Run the whole let from one place.",
  lede: "For letting agents and for landlords who manage their own properties. Your advert, the viewings, the application, the agreement and the tenancy all sit on one record, and your tenant and landlord each see their side of it.",
  /** The button goes to this path in the app, which asks a visitor to sign in first. */
  action: { label: "Create your agency account", appPath: "/start-agency" },
  signIn: "Already have an account? Sign in",
  /** An example advert, not a real one: it shows how an agency's name appears to renters. */
  preview: {
    label: "An example advert",
    price: "\u00a31,550",
    per: "pcm",
    area: "Chorlton",
    district: "M21",
    town: "Manchester",
    headline: "Three-bed semi with a driveway",
    facts: ["3 bed", "House"],
    status: "Available now",
    listedBy: "Listed by",
    advertiser: "Your agency's name",
    photoAlt: "",
    caption: "An advert as renters see it, with your name on it.",
  },
  run: {
    heading: "What you can run here, start to finish",
    intro: "Six stages, one record. Nothing is typed twice.",
    stages: [
      {
        title: "Advertise",
        text: "Add the property once, with photos, rent, deposit and the date it is free. Publish the advert and it appears in search under its town and postcode district.",
      },
      { title: "Viewings", text: "Renters request a viewing from the advert. You see every request in one list and reply from there." },
      {
        title: "Applications",
        text: "Applications arrive against the property. Record the checks you have done, such as Right to Rent and references, then accept or decline. A landlord can make the decision where the property says so.",
      },
      {
        title: "Agreement",
        text: "Upload your own tenancy agreement. The landlord can approve it first if you need that. Tenants download it, sign it and upload it, and you accept the signed copy.",
      },
      {
        title: "The tenancy",
        text: "Record rent as it comes in and issue receipts. Keep the deposit record, inspections, repairs reported by the tenant, complaints and messages in the same place. Landlords get statements and exports.",
      },
      {
        title: "Renewal or move-out",
        text: "Renew into a new linked tenancy, or work through notice, the check-out inspection and the deposit return summary.",
      },
    ],
  },
  who: {
    heading: "Two ways to use it",
    panels: [
      {
        title: "Letting agencies",
        text: "Run every property you manage, with your team working from the same lists.",
        ticks: [
          "Invite your staff",
          "Add landlords, who see only their own properties",
          "Landlords can approve agreements and read their statements",
          "Your data is kept separate from every other agency",
        ],
      },
      {
        title: "Landlords who manage their own lets",
        text: "Create your own workspace and use the same tools for your own properties.",
        ticks: [
          "Advertise, take viewings and applications",
          "Agreements, rent records and receipts",
          "Inspections, repairs and messages with your tenant",
        ],
      },
    ],
  },
  join: {
    heading: "How joining works",
    lede: "Three steps, about two minutes. The review happens once.",
    steps: [
      { title: "Create an account", text: "Sign up with your work email." },
      {
        title: "Set up your agency",
        text: "Add your agency's name, your redress scheme, your client money protection scheme and a link to your fees. Renters see these on your adverts, as stated by you.",
      },
      {
        title: "Publish your first advert",
        text: "We review your agency once, before that first advert goes live. After that your adverts go live when you publish them.",
      },
    ],
  },
  nots: {
    heading: "What it leaves to you, on purpose",
    intro: "We would rather be clear about the edges than surprise you later.",
    rows: [
      {
        title: "It never holds or moves money",
        text: "Rent and deposits are paid to you in the way you already use. Here they are records and receipts.",
      },
      {
        title: "It does not write your agreement",
        text: "You upload your own tenancy agreement. We do not supply the wording or check it.",
      },
      {
        title: "It does not run the checks for you",
        text: "You carry out referencing and Right to Rent checks yourself and record that they are done.",
      },
      {
        title: "It has no contractor marketplace",
        text: "Repairs are tracked from the tenant's report to the fix. Who does the work is up to you.",
      },
    ],
  },
  cta: {
    tagline: SITE_TAGLINE,
    text: "Create your agency account, set up your agency, and publish your first advert for review.",
    renters: "See what renters see",
    photoAlt: "A bright living room with a long bookshelf, a dining table and a yellow sofa",
  },
} as const;
