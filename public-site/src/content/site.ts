/**
 * The name of the site and the words of the frame around every page (header, footer). The name
 * lives here and nowhere else: every other text that needs it reads this constant.
 */
export const SITE_NAME = "Property Platform";

export const SITE_TAGLINE = "One Property. One Platform. Complete Control.";

export const FRAME = {
  skip: "Skip to the main content",
  home: `${SITE_NAME}, home`,
  nav: { rent: "Homes to rent", agents: "For agents and landlords", signIn: "Sign in" },
  menu: "Menu",
  footer: {
    rent: "Homes to rent",
    search: "Search homes to rent",
    allAreas: "All areas",
    renting: "Renting here",
    how: "How renting works",
    safe: "Staying safe",
    agents: "Agents and landlords",
    agentsHow: "How it works",
  },
} as const;
