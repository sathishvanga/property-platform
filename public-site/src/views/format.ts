const WHOLE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 0, maximumFractionDigits: 0 });
const PENCE = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function money(pence: number): string {
  return pence % 100 === 0 ? WHOLE.format(pence / 100) : PENCE.format(pence / 100);
}

/** Rent as entered: "£1,450 a month" or "£300 a week". */
export function rent(pence: number, frequency: "monthly" | "weekly"): string {
  return `${money(pence)} a ${frequency === "weekly" ? "week" : "month"}`;
}

export function date(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return iso;
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/** "about 1.5 miles"; the API already rounds to the nearest half mile. */
export function distance(miles: number): string {
  return `about ${miles} ${miles === 1 ? "mile" : "miles"}`;
}

export function bedrooms(n: number): string {
  return n === 0 ? "Studio" : `${n} bed`;
}

export const PROPERTY_TYPES: Record<string, string> = {
  flat: "Flat",
  house: "House",
  maisonette: "Maisonette",
  bungalow: "Bungalow",
  studio: "Studio",
  room: "Room",
  other: "Other",
};

export const FURNISHINGS: Record<string, string> = {
  furnished: "Furnished",
  part_furnished: "Part furnished",
  unfurnished: "Unfurnished",
};

export const REPORT_REASONS: Record<string, string> = {
  scam: "Suspected scam",
  discriminatory: "Discriminatory content",
  misleading: "Misleading information",
  already_let: "Already let",
  offensive: "Offensive content",
  other: "Other",
};

export const RADII = ["0.5", "1", "3", "5", "10", "20"];

export const SORTS: Record<string, string> = {
  newest: "Newest",
  price_asc: "Lowest price",
  price_desc: "Highest price",
  nearest: "Nearest",
};
