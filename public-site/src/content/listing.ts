import { SITE_NAME } from "./site";

/** The words of the property page apart from what its advertiser states. Markup: `views/listing.ts`. */
export const LISTING_PAGE = {
  crumbHome: "Homes to rent",
  photos: (n: number) => `Photos of this home, ${n} in all`,
  photo: (i: number, n: number) => `Photo ${i} of ${n}`,
  seeAll: (n: number) => (n === 1 ? "See the photo" : `See all ${n} photos`),
  viewer: { previous: "Previous", next: "Next", close: "Close" },
  panel: "Rent and next steps",
  deposit: "Deposit",
  availableFrom: "Available from",
  now: "Now",
  accepting: "Accepting applications",
  viewing: "Request a viewing",
  apply: "Apply for this home",
  small: "Asking for a viewing or applying creates your account, so the advertiser can reply. You pay nothing on this site.",
  closed: "Not accepting applications",
  closedText: "The advertiser is not taking viewing requests or applications for this home at the moment.",
  otherHomes: (place: string) => `See other homes in ${place}`,
  listedBy: "Listed by",
  facts: {
    heading: "Key facts",
    rent: "Rent",
    rentMonth: "Rent a month",
    deposit: "Deposit",
    availableFrom: "Available from",
    bedrooms: "Bedrooms",
    bathrooms: "Bathrooms",
    type: "Type",
    furnishing: "Furnishing",
    added: "Added",
  },
  about: "About this home",
  where: {
    heading: "Where it is",
    text: (district: string, town: string) =>
      `Around ${district}, ${town}. The advertiser shares the exact address when you arrange a viewing.`,
  },
  safety: {
    heading: "Before you pay anything",
    items: [
      { lead: "See the home in person first.", text: "Do not pay a deposit or rent for a home you have not been inside." },
      {
        lead: "You never pay through this site.",
        text: `${SITE_NAME} does not take payments. Rent and deposit go to the agent or landlord, and you should get a receipt.`,
      },
      {
        lead: "Check who you are dealing with.",
        text: "The name on any message or bank details should match the advertiser shown on this page.",
      },
    ],
    reportPrompt: "Something not right about this advert?",
    report: "Report this listing",
  },
  more: { heading: (town: string) => `More homes in ${town}`, all: (town: string) => `See all homes in ${town}` },
} as const;
