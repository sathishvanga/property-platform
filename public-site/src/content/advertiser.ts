/**
 * The words of "About this agent" on a listing (spec 12, D29, section 9.11). Words only: the
 * markup is in `views/listing.ts`.
 *
 * The block shows what the agent states about itself. The platform does not look into any of
 * it, so no word here may suggest that it did, and an empty item reads "Not recorded".
 */
export const ABOUT_AGENT = {
  heading: "About this agent",
  asStated: "These details are as stated by the agent. Property Platform has not checked them.",
  notRecorded: "Not recorded",
  redress: "Redress scheme",
  clientMoney: "Client money protection",
  noClientMoney: "The agent states that it does not hold client money",
  fees: "Fees",
  feesLink: "See the agent's fees",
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
