import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { formatDate } from "@/lib/format";
import { Button, Card, Dialog, StatusBadge, useToast } from "@/ui";

type ListingOut = components["schemas"]["ListingOut"];

export function PublishPanel({ listing }: { listing: ListingOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const linkId = useId();
  const [confirmClose, setConfirmClose] = useState(false);
  const applyUrl = `${window.location.origin}${listing.apply_path}`;
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["listings"] });
    await queryClient.invalidateQueries({ queryKey: ["property", listing.property_id] });
  };

  const publish = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/listings/{listing_id}/publish", { params: { path: { listing_id: listing.id } } })),
    onSuccess: async () => {
      await refresh();
      toast.show("Listing published");
    },
    onError: () => void refresh(),
  });

  // A refusal about photos is out of date once a photo becomes ready (or one is removed).
  const readyPhotos = listing.photos.filter((p) => p.status === "ready").length;
  const { reset: clearPublishError } = publish;
  useEffect(() => clearPublishError(), [readyPhotos, clearPublishError]);

  const close = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/listings/{listing_id}/close", { params: { path: { listing_id: listing.id } } })),
    onSuccess: async () => {
      setConfirmClose(false);
      await refresh();
      toast.show("Listing closed");
    },
    onError: (e) => {
      setConfirmClose(false);
      toast.show(errorText(e, "Could not close the listing"), "error");
      void refresh();
    },
  });

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(applyUrl);
      toast.show("Apply link copied");
    } catch {
      toast.show("Couldn't copy. Select the link and copy it instead.", "error");
    }
  };

  return (
    <Card title="Status">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={listing.status} />
        {listing.published_at && <span className="text-xs text-body">Published {formatDate(listing.published_at)}</span>}
      </div>
      {listing.status === "draft" && (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-body">Publish when the details and at least one photo are ready. The apply link starts working once the listing is published.</p>
          {publish.error != null && (
            <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
              {errorText(publish.error, "Could not publish the listing")}
            </p>
          )}
          <Button className="w-full md:w-auto" loading={publish.isPending} onClick={() => publish.mutate()}>Publish listing</Button>
        </div>
      )}
      {listing.status === "published" && (
        <div className="mt-3 space-y-3">
          <div>
            <label htmlFor={linkId} className="block text-sm font-semibold text-navy">Apply link</label>
            <input
              id={linkId}
              readOnly
              value={applyUrl}
              onFocus={(e) => e.currentTarget.select()}
              className="mt-1 h-11 w-full rounded-xl border border-line bg-surface px-3 text-sm text-navy"
            />
            <p className="mt-1 text-xs text-body">Share this link with people who want to apply.</p>
          </div>
          <div className="flex flex-col gap-2 md:flex-row">
            <Button variant="secondary" onClick={() => void copy()}>Copy apply link</Button>
            <Button variant="destructive" onClick={() => setConfirmClose(true)}>Close listing</Button>
          </div>
        </div>
      )}
      <Dialog
        open={confirmClose}
        title="Close this listing?"
        onClose={() => setConfirmClose(false)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setConfirmClose(false)}>Cancel</Button>
            <Button variant="destructive" loading={close.isPending} onClick={() => close.mutate()}>Close listing</Button>
          </>
        }
      >
        The apply link stops working and the public photos are removed. Applications already received stay open until you decide them.
      </Dialog>
    </Card>
  );
}
