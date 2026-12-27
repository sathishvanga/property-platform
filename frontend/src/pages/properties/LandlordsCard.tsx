import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Badge, Button, Card, Dialog, useToast } from "@/ui";
import { focusPageHeading } from "./focus";
import { AddLandlordDialog } from "./AddLandlordDialog";

type PropertyOut = components["schemas"]["PropertyOut"];
type LandlordOut = components["schemas"]["LandlordOut"];

export function LandlordsCard({ property }: { property: PropertyOut }) {
  const { can } = useAuth();
  const selfManaged = useSelfManaged();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [toRemove, setToRemove] = useState<LandlordOut | null>(null);
  const manage = property.can_manage && !property.archived_at;
  const onlyOne = property.landlords.length <= 1;
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["property", property.id] });

  const makePrimary = useMutation({
    mutationFn: async (userId: string) =>
      unwrap(
        await api.PUT("/api/v1/properties/{property_id}/landlords/{user_id}/primary", {
          params: { path: { property_id: property.id, user_id: userId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Primary landlord updated");
    },
    onError: (e) => toast.show(errorText(e, "Could not change the primary landlord"), "error"),
  });

  const remove = useMutation({
    mutationFn: async (userId: string) =>
      unwrap(
        await api.DELETE("/api/v1/properties/{property_id}/landlords/{user_id}", {
          params: { path: { property_id: property.id, user_id: userId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Landlord removed");
      focusPageHeading();
    },
    onError: (e) => toast.show(errorText(e, "Could not remove the landlord"), "error"),
    onSettled: () => setToRemove(null),
  });

  return (
    <Card title="Landlords">
      <ul className="divide-y divide-surface">
        {property.landlords.map((l) => (
          <li key={l.user_id} className="flex flex-col gap-2 py-2.5 md:flex-row md:items-center">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <div className="min-w-0 flex-1">
                {can("people.view") ? (
                  <Link to={`/people/${l.user_id}`} className="flex min-h-6 items-center text-sm font-semibold text-primary [overflow-wrap:anywhere]">{l.full_name}</Link>
                ) : (
                  <p className="truncate text-sm font-semibold text-navy">{l.full_name}</p>
                )}
                {l.email && <p className="truncate text-xs text-body">{l.email}</p>}
              </div>
              {l.is_primary && <Badge tone="blue">Primary</Badge>}
              {l.membership_status === "pending" && <Badge tone="amber">Invited</Badge>}
            </div>
            {manage && (!l.is_primary || !onlyOne) && !(selfManaged && l.is_primary) && (
              <div className="flex shrink-0 justify-end gap-2">
                {!l.is_primary && !selfManaged && (
                  <Button
                    variant="ghost"
                    aria-label={`Make primary landlord: ${l.full_name}`}
                    loading={makePrimary.isPending && makePrimary.variables === l.user_id}
                    onClick={() => makePrimary.mutate(l.user_id)}
                  >
                    Make primary
                  </Button>
                )}
                {!onlyOne && (
                  <Button variant="destructive" aria-label={`Remove ${l.full_name}`} onClick={() => setToRemove(l)}>
                    Remove
                  </Button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {manage && onlyOne && <p className="mt-2 text-xs text-body">A property always needs at least one landlord.</p>}
      {manage && (
        <>
          <Button variant="secondary" className="mt-3 w-full md:w-auto" onClick={() => setAdding(true)}>
            {selfManaged ? "Invite co-owner" : "Add landlord"}
          </Button>
          <AddLandlordDialog open={adding} property={property} onClose={() => setAdding(false)} />
          <Dialog
            open={toRemove !== null}
            title={`Remove ${toRemove?.full_name ?? ""}?`}
            onClose={() => setToRemove(null)}
            actions={
              <>
                <Button variant="secondary" onClick={() => setToRemove(null)}>Cancel</Button>
                <Button variant="destructive" loading={remove.isPending} onClick={() => toRemove && remove.mutate(toRemove.user_id)}>Remove</Button>
              </>
            }
          >
            They will no longer be a landlord of this property. Their account and history are kept.
          </Dialog>
        </>
      )}
    </Card>
  );
}
