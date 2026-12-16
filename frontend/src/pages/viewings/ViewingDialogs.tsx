import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { londonToIso, todayIso } from "@/lib/format";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, TextField, useToast } from "@/ui";
import { STAFF_CANCEL_CHOICES, STAFF_CANCEL_REASON_LABELS, type CancelReason } from "./labels";

type ViewingOut = components["schemas"]["ViewingOut"];
type Duration = 15 | 30 | 45 | 60;
const DURATIONS = [
  { value: "15", label: "15 minutes" },
  { value: "30", label: "30 minutes" },
  { value: "45", label: "45 minutes" },
  { value: "60", label: "60 minutes" },
];
const DAY_MS = 86_400_000;
const TIME = /^\d{2}:\d{2}$/;

function useSaved(viewing: ViewingOut, onClose: () => void) {
  const queryClient = useQueryClient();
  const toast = useToast();
  return async (updated: ViewingOut, message: string) => {
    queryClient.setQueryData(["viewing", viewing.id], updated);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["viewings"] }),
      queryClient.invalidateQueries({ queryKey: ["application"] }), // its Viewing row
    ]);
    toast.show(message);
    onClose();
  };
}

/** The booking rules of the API (spec 7), checked before sending. */
export function bookingErrors(date: string, time: string, now: Date = new Date()): FieldErrors {
  if (!date) return { date: "Choose a date" };
  if (!TIME.test(time)) return { time: "Choose a start time" };
  const starts = new Date(londonToIso(date, time)).getTime();
  if (starts <= now.getTime()) return { starts_at: "The viewing time must be in the future" };
  if (starts > now.getTime() + 90 * DAY_MS) return { starts_at: "The viewing must be within the next 90 days" };
  return {};
}

export function ScheduleDialog({ viewing, onClose }: { viewing: ViewingOut; onClose: () => void }) {
  const moving = viewing.status === "scheduled";
  const saved = useSaved(viewing, onClose);
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [duration, setDuration] = useState("30");
  const [instructions, setInstructions] = useState(viewing.arrival_instructions ?? "");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/schedule", {
          params: { path: { viewing_id: viewing.id } },
          body: { starts_at: londonToIso(date, time), duration_minutes: Number(duration) as Duration, arrival_instructions: instructions.trim() || null },
        }),
      ),
    onSuccess: (updated) => saved(updated, moving ? "Viewing moved" : "Viewing booked"),
  });
  const errors = { ...fieldErrors(save.error), ...clientErrors };
  const submit = () => {
    const found = bookingErrors(date, time);
    setClientErrors(found);
    if (Object.keys(found).length === 0) save.mutate();
  };
  return (
    <Dialog
      open
      title={moving ? "Move viewing" : "Offer a time"}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} onClick={submit}>{moving ? "Move viewing" : "Book viewing"}</Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>Times are UK time (Europe/London).{moving ? " Moving the viewing asks the applicant to confirm again." : ""}</p>
        <DateField label="Date" name="date" value={date} min={todayIso()} onChange={setDate} error={errors.date} required />
        <TextField label="Start time" name="time" type="time" value={time} onChange={setTime} error={errors.time ?? errors.starts_at} required />
        <SelectField label="Length" name="duration_minutes" value={duration} onChange={setDuration} options={DURATIONS} />
        <TextArea label="Arrival instructions (optional)" name="arrival_instructions" value={instructions} onChange={setInstructions} maxLength={500} rows={2} hint="For example: Ring flat 2, the agent will meet you outside." error={errors.arrival_instructions} />
        <FormError error={save.error} fallback="Could not save the viewing. Please try again." />
      </div>
    </Dialog>
  );
}

export function CancelDialog({ viewing, onClose }: { viewing: ViewingOut; onClose: () => void }) {
  const saved = useSaved(viewing, onClose);
  const [reason, setReason] = useState<CancelReason>("no_longer_available");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/cancel", {
          params: { path: { viewing_id: viewing.id } },
          body: { reason, note: note.trim() || null },
        }),
      ),
    onSuccess: (updated) => saved(updated, "Viewing cancelled"),
  });
  return (
    <Dialog
      open
      title="Cancel viewing"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Keep it</Button>
          <Button variant="destructive" loading={save.isPending} onClick={() => save.mutate()}>Cancel viewing</Button>
        </>
      }
    >
      <div className="space-y-3">
        <SelectField
          label="Reason"
          name="reason"
          value={reason}
          onChange={(v) => setReason(v as CancelReason)}
          options={STAFF_CANCEL_CHOICES.map((value) => ({ value, label: STAFF_CANCEL_REASON_LABELS[value] }))}
        />
        <TextArea label="Internal note (optional)" name="note" value={note} onChange={setNote} maxLength={1000} rows={2} hint="Never shown to the applicant." />
        <FormError error={save.error} fallback="Could not cancel the viewing. Please try again." />
      </div>
    </Dialog>
  );
}

export function OutcomeDialog({ viewing, onClose }: { viewing: ViewingOut; onClose: () => void }) {
  const saved = useSaved(viewing, onClose);
  const [outcome, setOutcome] = useState<"attended" | "no_show">(viewing.status === "no_show" ? "no_show" : "attended");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/viewings/{viewing_id}/outcome", {
          params: { path: { viewing_id: viewing.id } },
          body: { outcome, note: note.trim() || null },
        }),
      ),
    onSuccess: (updated) => saved(updated, "Outcome saved"),
  });
  return (
    <Dialog
      open
      title="Record outcome"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>Save outcome</Button>
        </>
      }
    >
      <div className="space-y-3">
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-navy">Did they attend?</legend>
          {(["attended", "no_show"] as const).map((value) => (
            <label key={value} className="flex min-h-11 items-center gap-3 text-sm text-navy">
              <input type="radio" name="outcome" value={value} checked={outcome === value} onChange={() => setOutcome(value)} className="h-5 w-5" />
              {value === "attended" ? "Attended" : "No-show"}
            </label>
          ))}
        </fieldset>
        <TextArea label="Internal note (optional)" name="note" value={note} onChange={setNote} maxLength={1000} rows={2} hint="Never shown to the applicant." />
        <FormError error={save.error} fallback="Could not save the outcome. Please try again." />
      </div>
    </Dialog>
  );
}
