import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { Button, Dialog, useToast } from "@/ui";
import { focusPageHeading } from "./focus";

type PropertyOut = components["schemas"]["PropertyOut"];

/** Edit for anyone who may edit the property; Archive only for the agency (`canArchive`). */
export function PropertyActions({ property, canArchive }: { property: PropertyOut; canArchive: boolean }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const archive = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/properties/{property_id}/archive", { params: { path: { property_id: property.id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["properties"] });
      await queryClient.invalidateQueries({ queryKey: ["property", property.id] });
      setConfirming(false);
      toast.show("Property archived");
      focusPageHeading();
    },
  });
  const close = () => {
    archive.reset();
    setConfirming(false);
  };
  if (property.archived_at) return null;
  return (
    <>
      <Link
        to={`/properties/${property.id}/edit`}
        className="inline-flex h-11 flex-1 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface md:flex-none"
      >
        Edit
      </Link>
      {canArchive && (
        <Button variant="destructive" className="flex-1 md:flex-none" onClick={() => setConfirming(true)}>Archive</Button>
      )}
      <Dialog
        open={confirming}
        title="Archive this property?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button variant="destructive" loading={archive.isPending} onClick={() => archive.mutate()}>Archive property</Button>
          </>
        }
      >
        <p>Archived properties are hidden from the list and kept for your records.</p>
        <p className="mt-2">You can't archive a property with a draft or active tenancy or a published listing.</p>
        {archive.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(archive.error, "Could not archive the property")}
          </p>
        )}
      </Dialog>
    </>
  );
}
