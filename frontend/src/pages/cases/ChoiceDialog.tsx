import { useState } from "react";
import { Button, Dialog, FormError, SelectField } from "@/ui";

/** A small dialog with one choice and Save: a handler, a priority. */
export function ChoiceDialog({
  title,
  label,
  initial,
  options,
  saving,
  error,
  onSave,
  onClose,
}: {
  title: string;
  label: string;
  initial: string;
  options: { value: string; label: string }[];
  saving: boolean;
  error: unknown;
  onSave: (value: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <Dialog open form title={title} onClose={onClose}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(value);
        }}
      >
        <SelectField label={label} name="choice" value={value} onChange={setValue} options={options} />
        <FormError error={error} fallback="Could not save the change" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            Save
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
