import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { Card, useToast } from "@/ui";

type PropertyOut = components["schemas"]["PropertyOut"];
type Authority = PropertyOut["approval_authority"];

export function ApprovalToggle({ property }: { property: PropertyOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  // Unreachable in practice: can_set_approval is false in self-managed workspaces, so this card
  // never renders there. The self-managed wording is kept only as a safe fallback.
  const selfManaged = useSelfManaged();
  const labelId = useId();
  const descriptionId = useId();
  const delegated = property.approval_authority === "agency";
  const update = useMutation({
    mutationFn: async (approval_authority: Authority) =>
      unwrap(
        await api.PUT("/api/v1/properties/{property_id}/approval-authority", {
          params: { path: { property_id: property.id } },
          body: { approval_authority },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["property", property.id] });
      toast.show("Approval authority updated");
    },
    onError: (e) => toast.show(errorText(e, "Could not update approval authority"), "error"),
  });
  return (
    <Card title="Application decisions">
      <div className="flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <p id={labelId} className="text-sm font-semibold text-navy">{selfManaged ? "Let someone else decide applications" : "Let the agency decide applications"}</p>
          <p id={descriptionId} className="text-xs text-body">
            {delegated
              ? selfManaged
                ? "Someone else approves or rejects applications for this property."
                : "The agency approves or rejects applications for this property."
              : "You approve or reject applications for this property."}
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={delegated}
          aria-labelledby={labelId}
          aria-describedby={descriptionId}
          aria-disabled={update.isPending}
          onClick={() => {
            if (update.isPending) return;
            update.mutate(delegated ? "landlord" : "agency");
          }}
          className="flex h-11 w-14 shrink-0 items-center justify-center rounded-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 aria-disabled:opacity-60"
        >
          <span className={`relative inline-flex h-7 w-12 items-center rounded-full transition ${delegated ? "bg-primary" : "bg-line"}`}>
            <span className={`inline-block h-5 w-5 rounded-full bg-white shadow transition ${delegated ? "translate-x-6" : "translate-x-1"}`} />
          </span>
        </button>
      </div>
    </Card>
  );
}
