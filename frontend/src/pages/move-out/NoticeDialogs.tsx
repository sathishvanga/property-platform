import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, useToast } from "@/ui";
import { MAX_NOTE, NOTICE_NOT_CHECKED, givenByOptions } from "./labels";
import { useRefreshTenancy, useSendOnce, type MoveOut } from "./queries";

type Problems = Record<string, string | undefined>;

function Actions({ pending, onClose, label }: { pending: boolean; onClose: () => void; label: string }) {
  return (
    <div className="flex justify-end gap-2 pt-2">
      <Button type="button" variant="secondary" disabled={pending} onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" loading={pending}>
        {label}
      </Button>
    </div>
  );
}

/** Spec 9, D9: who gave notice, when, and the last day it names. The last day becomes the scheduled end. */
export function RecordNoticeDialog({ moveOut, startDate, onClose }: { moveOut: MoveOut; startDate: string; onClose: () => void }) {
  const selfManaged = useSelfManaged();
  const [givenBy, setGivenBy] = useState("");
  const [givenOn, setGivenOn] = useState(moveOut.today);
  const [lastDay, setLastDay] = useState("");
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/notice", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { given_by: givenBy, given_on: givenOn, last_day: lastDay, note: note.trim() },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Notice recorded");
    },
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open panel title="Record notice" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next: Problems = {
            given_by: givenBy ? undefined : "Choose who gave notice",
            given_on: !givenOn
              ? "Enter the date the notice was given"
              : givenOn > moveOut.today
                ? "A notice cannot be dated in the future"
                : givenOn < startDate
                  ? "The notice cannot be dated before the tenancy started"
                  : undefined,
            last_day: !lastDay
              ? "Enter the last day the notice gives"
              : givenOn && lastDay < givenOn
                ? "The last day cannot be before the notice was given"
                : lastDay < startDate
                  ? "The last day cannot be before the tenancy started"
                  : undefined,
            note: note.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) sendOnce(save);
        }}
      >
        <p className="text-sm text-body">
          The last day becomes the tenancy's end date. A day after today is scheduled; today or an earlier day ends the tenancy now.
        </p>
        <p className="text-sm text-body">
          The notice period on record is {moveOut.notice_period_days} days. {NOTICE_NOT_CHECKED}
        </p>
        <SelectField label="Given by" name="given_by" value={givenBy} onChange={setGivenBy} options={givenByOptions(selfManaged)} required error={shown("given_by")} />
        <DateField
          label="Given on"
          name="given_on"
          value={givenOn}
          onChange={setGivenOn}
          min={startDate}
          max={moveOut.today}
          required
          hint={`Today is ${formatDate(moveOut.today)}`}
          error={shown("given_on")}
        />
        <DateField label="Last day" name="last_day" value={lastDay} onChange={setLastDay} min={givenOn || startDate} required error={shown("last_day")} />
        <TextArea
          label="Note (optional)"
          name="note"
          value={note}
          onChange={setNote}
          maxLength={MAX_NOTE}
          rows={3}
          hint="Tenants and landlords who can see this tenancy can read the note."
          error={shown("note")}
        />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not record the notice" />
        <Actions pending={save.isPending} onClose={onClose} label="Save" />
      </form>
    </Dialog>
  );
}

/** A notice is never edited: it is withdrawn with a reason, which cancels the scheduled end. */
export function WithdrawNoticeDialog({ moveOut, onClose }: { moveOut: MoveOut; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const refresh = useRefreshTenancy(moveOut.tenancy_id);
  const sendOnce = useSendOnce();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/notice/withdraw", {
          params: { path: { tenancy_id: moveOut.tenancy_id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Notice withdrawn");
    },
  });
  const server = fieldErrors(save.error);
  return (
    <Dialog open form title="Withdraw the notice" onClose={save.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const next = !reason.trim() ? "Give a reason" : reason.trim().length > MAX_NOTE ? "Enter up to 500 characters" : undefined;
          setProblem(next);
          if (!next) sendOnce(save);
        }}
      >
        <p className="text-sm text-body">
          The end date this notice set is removed and the tenancy carries on. The withdrawn notice is kept on record.
        </p>
        <TextArea label="Reason" name="reason" value={reason} onChange={setReason} maxLength={MAX_NOTE} rows={3} required error={problem ?? server.reason} />
        <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not withdraw the notice" />
        <Actions pending={save.isPending} onClose={onClose} label="Withdraw" />
      </form>
    </Dialog>
  );
}
