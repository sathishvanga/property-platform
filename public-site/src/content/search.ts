/**
 * The words of the results pages (`/to-rent` with a search, and the area pages). Words only: the
 * markup is in `views/search.ts`.
 */
const NUMBERS: Readonly<Record<number, string>> = { 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine" };

export const SEARCH_PAGE = {
  all: "Homes to rent",
  inPlace: "Homes to rent in",
  nearPlace: "Homes to rent near",
  crumbHome: "Homes to rent",
  crumbSearch: "Search",
  narrow: "Narrow to a district",
  description: (title: string) => `${title}: search homes from letting agents and landlords.`,
  filters: {
    heading: "Filters",
    skip: "Skip to the results",
    close: "Close",
    open: "Filters",
    place: "Place",
    changePlace: "Change place",
    where: "Where",
    location: "In a town, area or postcode district",
    or: "or",
    near: "Near a postcode or place",
    within: "Within",
    rent: "Rent a month",
    minRent: "Least rent, pounds a month",
    maxRent: "Most rent, pounds a month",
    least: "Least",
    most: "Most",
    bedrooms: "Bedrooms",
    atLeast: "At least",
    atMost: "At most",
    propertyType: "Property type",
    furnishing: "Furnishing",
    availableBy: "Available by",
    accepting: "Only homes accepting applications",
    clear: "Clear all",
    submit: "Show homes",
  },
  sort: { label: "Sort by", submit: "Sort" },
  chips: { label: "Filters applied", remove: "Remove filter: ", clear: "Clear all filters" },
  pager: { label: "Pages", previous: "Previous page", next: "Next page" },
  invalid: {
    heading: "Check the search options",
    text: "Some of the filters could not be used. Change them and search again.",
    open: "Change the filters",
    fields: {
      location: "Place",
      near: "Near",
      radius_miles: "Distance",
      min_rent_pcm: "Least rent",
      max_rent_pcm: "Most rent",
      min_beds: "Fewest bedrooms",
      max_beds: "Most bedrooms",
      property_type: "Property type",
      furnishing: "Furnishing",
      available_by: "Available by",
      sort: "Sort by",
      page: "Page",
    },
  },
  empty: {
    place: (place: string) => `No homes match in ${place}`,
    near: (radius: string, place: string) => `No homes match within ${radius} of ${place}`,
    notFound: (typed: string) => `No homes found for \u201c${typed}\u201d`,
    filtered: "No homes match these filters",
    nothing: "No homes are listed yet",
    nothingText: "Homes appear here as soon as the first advert goes live. Please check back soon.",
    text: (filters: number) =>
      filters === 0
        ? "Nothing is listed here at the moment. Try one of these."
        : filters === 1
          ? "Nothing is listed that fits the filter. Take it off above, or try one of these."
          : `Nothing is listed that fits ${filters === 2 ? "both" : `all ${NUMBERS[filters] ?? filters}`} filters. Take one off above, or try one of these.`,
    didYouMean: "Did you mean one of these?",
    further: "Look a little further",
    drop: "Keep the area, drop the other filters",
    dropFilters: "Drop the filters",
    dropPlace: (place: string) => `Show every home in ${place}`,
    dropNear: (radius: string) => `Show every home within ${radius}`,
    dropAll: "Show every home",
    browse: "Browse a whole town",
  },
} as const;
