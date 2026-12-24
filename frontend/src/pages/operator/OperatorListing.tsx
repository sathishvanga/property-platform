import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatMoney, formatRent } from "@/lib/format";
import { FURNISHING_LABELS, PROPERTY_TYPE_LABELS, REPORT_REASON_LABELS, label, toOptions } from "@/lib/labels";
import { useFocusFallback } from "@/lib/useFocusFallback";
import { useSendOnce } from "@/lib/useSendOnce";
import { Badge, Button, Card, Dialog, FormError, KeyValue, LoadError, PageHeader, SelectField, Spinner, TextArea, useToast } from "@/ui";
import { notPublicText } from "./PublicBadge";
import { OPERATOR_KEY, useOperatorListing, type OperatorListingDetail } from "./queries";

type TakeDown = components["schemas"]["TakeDownIn"];
type Action = "take-down" | "restore" | "dismiss";
const DONE: Record<Action, string> = { "take-down": "Listing taken down", restore: "Listing restored", dismiss: "Reports dismissed" };

/** A listing as the public sees it, its take-down and its open reports (spec 7.3). */
export function OperatorListing() {
  const { slug = "" } = useParams();
  const detail = useOperatorListing(slug);
  if (detail.isPending) return <Spinner />;
  if (detail.isError) return <LoadError error={detail.error} thing="listing" />;
  return <OperatorListingBody detail={detail.data} />;
}

function OperatorListingBody({ detail }: { detail: OperatorListingDetail }) {
  const { canOperate } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const [open, setOpen] = useState<Action | null>(null);
  const page = useRef<HTMLDivElement>(null);
  // The button that opened a dialog goes with what it did ("Take down" is now "Restore", the
  // reports have left): focus goes to the top of the page, where what can be done now is.
  useFocusFallback(open !== null, page);
  const [reason, setReason] = useState("scam");
  const [note, setNote] = useState("");
  const { listing, moderation, open_reports: reports, slug } = detail;

  const act = useMutation({
    networkMode: "always",
    mutationFn: async (action: Action) => {
      const path = { params: { path: { slug } } };
      if (action === "take-down") return unwrap(await api.POST("/api/v1/operator/listings/{slug}/take-down", { ...path, body: { reason: reason as TakeDown["reason"], note } }));
      if (action === "restore") return unwrap(await api.POST("/api/v1/operator/listings/{slug}/restore", { ...path, body: { note } }));
      return unwrap(await api.POST("/api/v1/operator/listings/{slug}/dismiss", path));
    },
    onSuccess: async (updated, action) => {
      queryClient.setQueryData([OPERATOR_KEY, "listing", slug], updated);
      await Promise.all(["reports", "lookup", "overview", "activity", "workspace"].map((part) => queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, part] })));
      setOpen(null);
      setNote("");
      toast.show(DONE[action]);
    },
    // Refused: someone else may have acted on it first, so the page behind the dialog is read again.
    onError: () => void queryClient.invalidateQueries({ queryKey: [OPERATOR_KEY, "listing", slug] }),
  });
  const errors = fieldErrors(act.error);
  // Each question starts without the answer to an earlier one.
  const ask = (action: Action) => {
    act.reset();
    setOpen(action);
  };
  const close = () => {
    if (!act.isPending) setOpen(null);
  };
  const moderate = canOperate("marketplace.listings.moderate");

  return (
    <div ref={page} tabIndex={-1} role="group" aria-label="Listing" className="space-y-4 outline-none">
      <PageHeader
        back="/operator/reports"
        title={listing?.headline ?? slug}
        subtitle={listing ? `${listing.area_label}, ${listing.town} ${listing.postcode_district}` : "No longer on the marketplace"}
        actions={
          moderate && (
            <>
              {listing && !moderation && <Button variant="destructive" onClick={() => ask("take-down")}>Take down</Button>}
              {moderation && <Button onClick={() => ask("restore")}>Restore</Button>}
              {reports.length > 0 && !moderation && <Button variant="secondary" onClick={() => ask("dismiss")}>Dismiss reports</Button>}
            </>
          )
        }
      />
      {moderation && (
        <Card title="Taken down">
          <KeyValue
            rows={[
              { label: "Reason", value: label(REPORT_REASON_LABELS, moderation.reason) },
              { label: "Since", value: formatDate(moderation.hidden_at) },
              { label: "Note", value: moderation.note },
            ]}
          />
        </Card>
      )}
      {!listing && (
        <Card>
          <p className="text-sm text-body">This listing is no longer on the marketplace.</p>
        </Card>
      )}
      {listing && (
        <Card title={listing.not_public ? "The listing" : "The listing as the public sees it"}>
          {listing.not_public && <p className="mb-3 text-sm font-semibold text-navy">{notPublicText(listing.not_public)}</p>}
          {listing.photos[0] && <img src={listing.photos[0].thumb_url} alt="First photo" className="mb-3 h-40 rounded-card object-cover" />}
          <KeyValue
            rows={[
              { label: "Rent", value: formatRent(listing.rent_pence, listing.rent_frequency) },
              { label: "Deposit", value: listing.deposit_pence == null ? "-" : formatMoney(listing.deposit_pence) },
              { label: "Available from", value: formatDate(listing.available_from) },
              { label: "Home", value: `${listing.bedrooms} bed ${label(PROPERTY_TYPE_LABELS, listing.property_type).toLowerCase()}, ${label(FURNISHING_LABELS, listing.furnishing).toLowerCase()}` },
              { label: "Listed by", value: listing.advertiser_label },
              { label: "Code", value: listing.slug },
            ]}
          />
          <p className="mt-3 whitespace-pre-line text-sm text-navy">{listing.description}</p>
        </Card>
      )}
      <Card title={`Open reports (${reports.length})`}>
        {reports.length === 0 ? (
          <p className="text-sm text-body">No open reports.</p>
        ) : (
          <ul className="divide-y divide-line">
            {reports.map((r) => (
              <li key={r.id} className="space-y-1 py-3">
                <div className="flex items-center gap-2">
                  <Badge tone="amber">{label(REPORT_REASON_LABELS, r.reason)}</Badge>
                  <span className="text-xs text-body">{formatDate(r.created_at)}</span>
                </div>
                {r.note && <p className="whitespace-pre-line text-sm text-navy">{r.note}</p>}
                {r.contact_email && <p className="text-xs text-body">{`Reply to ${r.contact_email}`}</p>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Dialog
        open={open === "take-down"}
        form
        title="Take down this listing?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" disabled={act.isPending} onClick={close}>Cancel</Button>
            <Button variant="destructive" loading={act.isPending} disabled={!note.trim()} onClick={() => sendOnce(act, "take-down")}>Take down</Button>
          </>
        }
      >
        <p className="mb-3">It leaves search at once, its page shows it is no longer available and new applications stop. The agency or landlord sees the reason.</p>
        <div className="space-y-3">
          <SelectField label="Reason" name="reason" value={reason} onChange={setReason} options={toOptions(REPORT_REASON_LABELS)} error={errors.reason} />
          <TextArea label="Note for the record" name="note" value={note} onChange={setNote} maxLength={1000} error={errors.note} required />
          <FormError error={act.error} fallback="Could not take the listing down. Please try again." />
        </div>
      </Dialog>
      <Dialog
        open={open === "restore"}
        form
        title="Restore this listing?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" disabled={act.isPending} onClick={close}>Cancel</Button>
            <Button loading={act.isPending} disabled={!note.trim()} onClick={() => sendOnce(act, "restore")}>Restore</Button>
          </>
        }
      >
        <p className="mb-3">It returns to search if it is still published.</p>
        <TextArea label="Note for the record" name="restore-note" value={note} onChange={setNote} maxLength={1000} error={errors.note} required />
        <FormError error={act.error} fallback="Could not restore the listing. Please try again." />
      </Dialog>
      <Dialog
        open={open === "dismiss"}
        title="Dismiss these reports?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" disabled={act.isPending} onClick={close}>Cancel</Button>
            <Button loading={act.isPending} onClick={() => sendOnce(act, "dismiss")}>Dismiss reports</Button>
          </>
        }
      >
        The listing stays as it is. The reports leave the queue.
        <FormError error={act.error} fallback="Could not dismiss the reports. Please try again." />
      </Dialog>
    </div>
  );
}
