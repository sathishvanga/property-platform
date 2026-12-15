import type { Listing } from "@/api/client";
import type { SiteConfig } from "@/config";
import { safeImageUrl } from "@/views/listing";

/** schema.org data for a listing page. Public fields only; never a street address. */
export function listingJsonLd(listing: Listing, cfg: SiteConfig): Record<string, unknown> {
  const url = `${cfg.siteUrl}/property/${listing.slug}`;
  const price = listing.rent_pence / 100;
  return {
    "@context": "https://schema.org",
    "@type": "RealEstateListing",
    url,
    name: listing.headline,
    description: listing.description,
    datePosted: listing.published_at,
    // The same http(s)-only rule as the page's img tags.
    image: listing.photos.map((p) => safeImageUrl(p.large_url)).filter((u): u is string => u !== null),
    offers: {
      "@type": "Offer",
      price,
      priceCurrency: "GBP",
      availabilityStarts: listing.available_from,
      priceSpecification: {
        "@type": "UnitPriceSpecification",
        price,
        priceCurrency: "GBP",
        unitText: listing.rent_frequency === "weekly" ? "WEEK" : "MONTH",
      },
      offeredBy: { "@type": "Organization", name: listing.advertiser_label },
    },
    contentLocation: {
      "@type": "Place",
      address: {
        "@type": "PostalAddress",
        addressLocality: listing.town,
        postalCode: listing.postcode_district,
        addressCountry: "GB",
      },
    },
  };
}
