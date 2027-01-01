import { SITE_NAME } from "./site";

/**
 * The words of "Who is letting this home" on a listing (spec 12, D29, section 9.11). Words only:
 * the markup is in `views/listing.ts`.
 *
 * The block shows what the agent states about itself. The platform does not look into any of
 * it, so no word here may suggest that it did, and an empty item reads "Not recorded". What the
 * platform does do is look at each agency and each landlord's own workspace once before the first
 * advert goes live. That look does not show that a landlord owns the home, so nothing says so.
 * That a private landlord is the landlord is what they say when they set up their workspace,
 * not something the platform knows, so the block says who says it.
 */
export const ABOUT_AGENT = {
  heading: "Who is letting this home",
  agentTag: "Letting agent",
  landlordTag: "Private landlord",
  statedLead: "As stated by the agent.",
  statedText: `${SITE_NAME} has not checked these details. We reviewed this agent once, before their first advert went live, and we do not check each advert.`,
  landlordLead: "This advertiser says they are the landlord.",
  landlordText: "We have not checked this, and we do not check each advert.",
  /** For an API that says nothing about the advertiser: the one thing that is true of every advert. */
  notChecked: "We do not check each advert.",
  notRecorded: "Not recorded",
  redress: "Redress scheme",
  clientMoney: "Client money protection",
  noClientMoney: "The agent states that it does not hold client money",
  fees: "Fees",
  feesLink: "See this agent's fees",
  /** A scheme the agent named that is not in the lists below. */
  anotherScheme: "Another scheme",
} as const;

/** Names of the redress schemes, by the key the API sends. */
export const REDRESS_SCHEMES: Readonly<Record<string, string>> = {
  tpo: "The Property Ombudsman",
  property_redress: "Property Redress",
  other: ABOUT_AGENT.anotherScheme,
};

/** Names of the client money protection schemes, by the key the API sends. */
export const CLIENT_MONEY_SCHEMES: Readonly<Record<string, string>> = {
  client_money_protect: "Client Money Protect",
  money_shield: "Money Shield",
  propertymark: "Propertymark",
  rics: "RICS",
  safeagent: "Safeagent",
  ukala: "UKALA",
  other: ABOUT_AGENT.anotherScheme,
};

export function withMembershipNumber(scheme: string, number: string): string {
  return number ? `${scheme}, membership number ${number}` : scheme;
}
