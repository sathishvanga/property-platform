import { useState } from "react";
import type { components } from "@/api/schema";
import { formatDate, formatMoney, formatRent } from "@/lib/format";
import { FURNISHING_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
import { Card } from "@/ui";

type PublicListingOut = components["schemas"]["PublicListingOut"];

export function ListingSummary({ listing }: { listing: PublicListingOut }) {
  const [current, setCurrent] = useState(0);
  const photos = listing.photos;
  const main = photos[current];
  const facts = [
    { label: "Rent", value: formatRent(listing.rent_pence, listing.rent_frequency) },
    ...(listing.deposit_pence != null ? [{ label: "Deposit", value: formatMoney(listing.deposit_pence) }] : []),
    { label: "Available from", value: formatDate(listing.available_from) },
    { label: "Bedrooms", value: String(listing.bedrooms) },
    { label: "Bathrooms", value: String(listing.bathrooms) },
    { label: "Type", value: label(PROPERTY_TYPE_LABELS, listing.property_type) },
    { label: "Furnishing", value: label(FURNISHING_LABELS, listing.furnishing) },
  ];
  return (
    <article className="space-y-4">
      {main && (
        <figure>
          <img
            src={main.large_url}
            alt={`Photo ${current + 1} of ${photos.length}`}
            width={main.width}
            height={main.height}
            className="aspect-[3/2] w-full rounded-card object-cover"
          />
          {photos.length > 1 && (
            <ul className="mt-2 flex gap-2 overflow-x-auto" aria-label="More photos">
              {photos.map((p, i) => (
                <li key={p.thumb_url}>
                  <button
                    type="button"
                    aria-label={`Show photo ${i + 1}`}
                    aria-current={i === current ? "true" : undefined}
                    onClick={() => setCurrent(i)}
                    className={`block h-16 w-24 overflow-hidden rounded-lg border-2 ${i === current ? "border-primary" : "border-transparent"}`}
                  >
                    <img src={p.thumb_url} alt="" className="h-full w-full object-cover" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </figure>
      )}
      <div>
        <h1 className="text-2xl font-bold text-navy">{listing.headline}</h1>
        <p className="text-sm text-body">{`${listing.area_label}, ${listing.postcode_district}`}</p>
      </div>
      <Card>
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
          {facts.map((f) => (
            <div key={f.label}>
              <dt className="text-xs text-body">{f.label}</dt>
              <dd className="text-sm font-semibold text-navy">{f.value}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <p className="whitespace-pre-line text-sm text-navy">{listing.description}</p>
      <p className="text-xs text-body">Listed by {listing.agency.name}</p>
    </article>
  );
}
