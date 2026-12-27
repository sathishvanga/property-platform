import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { Button, Dialog, FormError, TextArea, useToast } from "@/ui";
import { rentKey, type RentAccount } from "./queries";

const MAX_PAUSE_NOTE = 200;

function useSavePause(tenancyId: string) {
  const queryClient = useQueryClient();
  const key = rentKey(tenancyId);
  return useMutation({
    // Sent at once: offline it fails with a message instead of waiting and pausing later.
    networkMode: "always",
    mutationFn: async (body: { paused: boolean; note: string }) =>
      unwrap(await api.PUT("/api/v1/tenancies/{tenancy_id}/rent/reminders", { params: { path: { tenancy_id: tenancyId } }, body })),
    onSuccess: async (saved) => {
      // A read already in flight is older than this answer.
      await queryClient.cancelQueries({ queryKey: key, exact: true });
      queryClient.setQueryData(key, saved);
    },
    // After any outcome: a lost response may hide a save that succeeded. Not awaited, so the
    // message does not wait for a refetch that may be failing too.
    onSettled: () => void queryClient.invalidateQueries({ queryKey: key }),
  });
}

/** The managing side's pause of rent reminders for one tenancy (spec 6b). Tenants and landlords
 * never see it: the server sends no pause for them. */
export function ReminderPause({ account }: { account: RentAccount }) {
  const [pausing, setPausing] = useState(false);
  const resume = useSavePause(account.tenancy_id);
  const toast = useToast();
  if (account.reminders_paused === null || account.reminders_paused === undefined) return null;
  // Reminders apply only to an active, tracked tenancy.
  if (account.tenancy_status !== "active" || !account.tracked || account.purged) return null;
  return (
    <div className="mt-3 space-y-2 border-t border-surface pt-3 text-sm text-body">
      <p className="whitespace-pre-line break-words">
        <span className="font-semibold text-navy">Reminders: </span>
        {account.reminders_paused ? `Paused${account.reminders_pause_note ? `: ${account.reminders_pause_note}` : ""}` : "Not paused"}
      </p>
      {account.can_pause &&
        (account.reminders_paused ? (
          <Button
            variant="secondary"
            loading={resume.isPending}
            onClick={() =>
              resume.mutate(
                { paused: false, note: "" },
                {
                  onSuccess: () => toast.show("Reminders resumed"),
                  onError: (e) => toast.show(errorText(e, "Could not resume the reminders"), "error"),
                },
              )
            }
          >
            Resume reminders
          </Button>
        ) : (
          <Button variant="secondary" onClick={() => setPausing(true)}>
            Pause reminders
          </Button>
        ))}
      {pausing && <PauseDialog tenancyId={account.tenancy_id} onClose={() => setPausing(false)} />}
    </div>
  );
}

/** Mounted only while open; a failed save keeps the note. */
function PauseDialog({ tenancyId, onClose }: { tenancyId: string; onClose: () => void }) {
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const save = useSavePause(tenancyId);
  const toast = useToast();
  const server = fieldErrors(save.error).note;
  return (
    <Dialog open form title="Pause rent reminders?" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = note.trim().length > MAX_PAUSE_NOTE ? `Enter up to ${MAX_PAUSE_NOTE} characters` : undefined;
          setProblem(next);
          if (!next)
            save.mutate(
              { paused: true, note: note.trim() },
              {
                onSuccess: () => {
                  toast.show("Reminders paused");
                  onClose();
                },
              },
            );
        }}
      >
        <p className="text-sm text-body">The tenants of this tenancy get no rent reminders until you resume them. You get no late rent alerts for it either.</p>
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={MAX_PAUSE_NOTE} rows={3} hint="Only the managing side sees this note" error={problem ?? server} />
        <FormError error={server ? null : save.error} fallback="Could not pause the reminders" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending}>
            Pause reminders
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
