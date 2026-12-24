import { useState, type FormEvent } from "react";
import { formatRent } from "@/lib/format";
import { REPORT_REASON_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner, TextField } from "@/ui";
import { PublicBadge } from "./PublicBadge";
import { useListingLookup } from "./queries";

/** Find a published or taken-down listing by its slug or headline (spec 7.3). */
export function ListingLookup() {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const found = useListingLookup(q);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setQ(text.trim());
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Listings" subtitle="Find a listing on the marketplace" />
      <form onSubmit={submit} className="flex items-end gap-2" role="search">
        <div className="flex-1">
          <TextField label="Listing code or headline" name="q" value={text} onChange={setText} hint="At least 2 characters" />
        </div>
        <Button type="submit" disabled={text.trim().length < 2}>Search</Button>
      </form>
      {q.length >= 2 &&
        (found.isPending ? (
          <Spinner />
        ) : found.isError ? (
          <LoadError error={found.error} thing="listings" />
        ) : found.data.length === 0 ? (
          <EmptyState title="No listings found" text="Check the code, or try fewer words." />
        ) : (
          <Card>
            <ul className="divide-y divide-line">
              {found.data.map((l) => (
                <li key={l.slug}>
                  <LinkRow
                    to={`/operator/listings/${l.slug}`}
                    icon="photo"
                    title={l.headline}
                    lines={[`${l.town} ${l.postcode_district} · ${formatRent(l.rent_pence, l.rent_frequency)}`, `${l.slug} · ${l.advertiser_label}`]}
                    badge={l.hidden_reason ? <Badge tone="red">{`Taken down: ${label(REPORT_REASON_LABELS, l.hidden_reason)}`}</Badge> : <PublicBadge why={l.not_public} />}
                  />
                </li>
              ))}
            </ul>
          </Card>
        ))}
    </div>
  );
}
