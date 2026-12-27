import { useState } from "react";
import { fieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, TextArea } from "@/ui";
import { MAX_TEXT } from "./labels";

/** A dialog that asks for one required text: "What is still wrong?", "Why is this being escalated?". */
export function TextDialog({
  title,
  label,
  submitLabel,
  saving,
  error,
  field,
  warning,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  submitLabel: string;
  saving: boolean;
  error: unknown;
  field: string;
  /** Who else will read what is typed, said above the box. */
  warning?: string;
  onSave: (value: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState("");
  const [missing, setMissing] = useState(false);
  const server = fieldErrors(error)[field];
  return (
    <Dialog open form title={title} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim() === "") setMissing(true);
          else onSave(value);
        }}
      >
        {warning && <p className="text-sm text-body">{warning}</p>}
        <TextArea label={label} name={field} value={value} onChange={setValue} maxLength={MAX_TEXT} rows={4} required error={missing ? "Add a note to explain this change" : server} />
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
