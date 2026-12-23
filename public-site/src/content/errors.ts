/** The words of the error pages. Markup: `views/errors.ts`. */
export const ERROR_PAGES = {
  search: "Search homes to rent",
  quick: "Or start with a town",
  notFound: {
    title: "Page not found",
    plate: "No such page",
    code: "404",
    text: "There are no homes listed here at the moment. The address may be wrong, or the page may have moved.",
  },
  gone: {
    title: "This property is no longer available",
    plate: "No longer listed",
    text: "It may have been let or taken off the market.",
  },
  unavailable: {
    title: "Temporarily unavailable",
    plate: "Back soon",
    text: "We can't show homes to rent right now. Please try again in a few minutes.",
  },
  rateLimited: {
    title: "Too many requests",
    plate: "One moment",
    text: "Please wait a minute and try again.",
  },
} as const;
