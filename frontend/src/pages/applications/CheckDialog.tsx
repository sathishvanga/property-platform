import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, DateField, Dialog, FormError, SelectField, TextArea, useFocusFirstError, useToast } from "@/ui";

type CheckOut = components["schemas"]["CheckOut"];
type CheckIn = components["schemas"]["CheckIn"];
type Person = components["schemas"]["ApplicationPersonOut"];

const RESULTS = [
  { value: "", label: "Choose a result" },
  { value: "passed", label: "Passed" },
  { value: "failed", label: "Failed" },
  { value: "not_required", label: "Not required" },
];

export function CheckDialog({ applicationId, person, check, onClose }: { applicationId: string; person: Person; check: CheckOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const formRef = useRef<HTMLFormElement>(null);
  const [status, setStatus] = useState<string>(check.status === "pending" ? "" : check.status);
  const [note, setNote] = useState(check.note ?? "");
  const [followUp, setFollowUp] = useState(check.follow_up_on ?? "");
  const [attempt, setAttempt] = useState(0);
  const [clientErrors, setClientErrors] = useState<Record<string, string>>({});
  useFocusFirstError(formRef, attempt);

  const save = useMutation({
    mutationFn: async () => {
      const body: CheckIn = { status: status as CheckIn["status"], note: note.trim() || null, follow_up_on: followUp || null };
      return unwrap(
        await api.PUT("/api/v1/applications/{application_id}/people/{person_id}/checks/{check_type_key}", {
          params: { path: { application_id: applicationId, person_id: person.id, check_type_key: check.check_type_key } },
          body,
        }),
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["application", applicationId] });
      await queryClient.invalidateQueries({ queryKey: ["applications"] });
      toast.show("Check recorded");
      onClose();
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const errors = { ...fieldErrors(save.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!status) {
      setClientErrors({ status: "Choose a result" });
      setAttempt((a) => a + 1);
      return;
    }
    setClientErrors({});
    save.mutate();
  };

  return (
    <Dialog open panel title={`${check.name}: ${person.full_name}`} onClose={onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <SelectField label="Result" name="status" value={status} onChange={(v) => { setStatus(v); setClientErrors({}); }} options={RESULTS} error={errors.status} />
        <TextArea label="Note (optional)" name="note" value={note} onChange={setNote} maxLength={1000} rows={3} error={errors.note} />
        <DateField
          label="Follow-up date (optional)"
          name="follow_up_on"
          value={followUp}
          onChange={setFollowUp}
          error={errors.follow_up_on}
          hint={check.check_type_key === "right_to_rent" ? "For time-limited permission to rent, the date to check again." : undefined}
        />
        <FormError error={save.error} fallback="Could not record the result" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" loading={save.isPending}>Save result</Button>
        </div>
      </form>
    </Dialog>
  );
}
