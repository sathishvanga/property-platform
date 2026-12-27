import { useState } from "react";
import { fieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, TextArea } from "@/ui";
import { MAX_NOTE } from "./labels";

/** A dialog with one note of up to 1,000 characters: a reason, "What happened?", "What was done?". */
export function NoteDialog({
  title,
  label,
  submitLabel,
  field,
  saving,
  error,
  required,
  missing,
  note,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  submitLabel: string;
  field: string;
  saving: boolean;
  error: unknown;
  required: boolean;
  missing?: string;
  note?: string;
  onSave: (value: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const server = fieldErrors(error)[field];
  return (
    <Dialog open form title={title} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const length = value.trim().length;
          if (required && length === 0) setProblem(missing ?? "Give a reason");
          else if (length > MAX_NOTE) setProblem("Enter up to 1,000 characters");
          else onSave(value);
        }}
      >
        <TextArea label={label} name={field} value={value} onChange={setValue} maxLength={MAX_NOTE} rows={4} required={required} error={problem ?? server} />
        {note && <p role="note" className="text-xs text-body">{note}</p>}
        <FormError error={server ? null : error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
