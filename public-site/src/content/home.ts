import { SITE_NAME } from "./site";

/**
 * The words of the home page (`/to-rent` with no search). Words only: the markup is in
 * `views/home.ts`.
 *
 * What is said about review is what the platform does: a letting agency is looked at once
 * before its first advert goes live. A landlord managing their own homes is looked at once too;
 * the words here speak of letting agents only, and do not say that a landlord owns the home.
 *
 * Nothing here says more than that. The platform shows who advertises a home; it does not know
 * who a private landlord is. It gives renters ways to deal with a fake advertiser or a hurried
 * payment (a review of agents, reports, no payments on the site); it does not take either away.
 */
export const HOME_PAGE = {
  title: "Homes to rent from letting agents and landlords",
  description:
    "Search homes to rent by town, area or postcode district. Every letting agent is reviewed before their first advert goes live.",
  hero: {
    heading: "Find a home to rent. See who is advertising it.",
    lede: "Every letting agent here is reviewed before their first advert goes live. Browse without an account, then ask for a viewing when you find the one.",
    label: "Where do you want to live?",
    placeholder: "Town, area or postcode",
    bedrooms: "Bedrooms",
    rent: "Rent",
    submit: "Search homes",
    hint: "Try a town, a postcode district such as E17, or a full postcode.",
    near: "Search near a postcode instead",
    quick: "Or start with a town",
    seeHome: "See this home",
  },
  areas: {
    heading: "Homes to rent by area",
    intro: "Pick a town, or go straight to a postcode district.",
    none: "No homes are listed yet",
    noneText: "Homes appear here as soon as the first advert goes live. Please check back soon.",
    /** Homes are listed, but none in a place the postcode data knows, so there is no area to list. */
    noAreas: "No areas to browse yet",
    noAreasText: "Search by town, area or postcode district above, or look through the newest homes below.",
    moreTowns: "More towns",
  },
  newest: { heading: "Newest homes", all: "See all the newest homes" },
  how: {
    heading: "How renting works here",
    lede: "One account takes you from the first viewing to the day you move out. You only create it when you ask for a viewing or apply.",
    photoAlt: "A lived-in living room with a grey sofa, bookshelves and house plants",
    steps: [
      { title: "Find a home", text: "Search by town, area or postcode district. You do not need an account to look." },
      {
        title: "Ask for a viewing",
        text: "Request a viewing from the property page. This creates your account, so the agent or landlord can reply to you.",
      },
      { title: "Apply", text: "Apply from the same page. Your account shows where your application has got to and the decision." },
      {
        title: "Sign the agreement",
        text: "Download the tenancy agreement, sign it and upload it. The agreement comes from the agent or landlord, not from us.",
      },
      { title: "Move in", text: "When your signed agreement is accepted, your tenancy starts." },
    ],
    last: {
      title: "Run your tenancy from the same account",
      text: "Everything about the home stays in one place for as long as you live there.",
      list: ["Rent records and receipts", "Report a repair", "Inspection visits", "Messages", "Your signed agreement"],
    },
  },
  safer: {
    heading: "Why renting here is safer",
    lede: "Most rental scams rely on a fake advertiser and a payment made in a hurry. Here is what we do about both.",
    items: [
      { title: "Letting agents are reviewed first", text: "We review every letting agent once, before their first advert goes live." },
      {
        title: "Anyone can report a listing",
        text: "Every property page has a report link. Reports go to our team, and we can take a listing down.",
      },
      {
        title: "Nothing to pay on this site",
        text: `${SITE_NAME} never holds or moves money. Browsing, viewing and applying cost nothing here.`,
      },
    ],
    note: "We do not visit homes or check each advert, so see a home in person before you pay anyone.",
  },
  pointer: {
    heading: "Letting agent or landlord?",
    lede: "Advertise a home here, then run viewings, applications, agreements and the tenancy from the same place.",
    action: "See how it works for agents",
  },
} as const;
