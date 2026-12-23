import { useEffect, useState, type RefObject } from "react";
import { fieldErrors, type FieldErrors } from "@/api/errors";
import { useFocusFirstError } from "@/ui";

const without = (all: FieldErrors, keys: string[]) => Object.fromEntries(Object.entries(all).filter(([key]) => !keys.includes(key)));

/** The messages under a form's fields, from the form's own checks and from the API's answer, as
 * one map with one behaviour everywhere (review L10, L16):
 *
 * - `errors[field]` is the form's own message, or else the API's for that field;
 * - `touch(field)` is called when the person edits a field: both messages for it go at once,
 *   because neither describes what is now typed;
 * - `check(found)` takes the form's own messages before a send and answers whether to send.
 *
 * Focus goes to the first field with a message after a failed check and after each answer from
 * the API. `error` is the mutation's error; `form` is the element that holds the fields. */
export function useFormErrors(error: unknown, form: RefObject<HTMLElement>) {
  const [own, setOwn] = useState<FieldErrors>({});
  // Fields edited since the last answer: the API's message no longer describes them.
  const [edited, setEdited] = useState<string[]>([]);
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(form, attempt);
  // After the answer is on the screen, so that focus can go to the first field the API refused.
  useEffect(() => {
    if (!error) return;
    setEdited([]);
    setAttempt((a) => a + 1);
  }, [error]);

  const errors: FieldErrors = { ...without(fieldErrors(error), edited), ...own };
  const touch = (field: string) => {
    setOwn((prev) => (field in prev ? without(prev, [field]) : prev));
    setEdited((prev) => (prev.includes(field) ? prev : [...prev, field]));
  };
  const check = (found: FieldErrors): boolean => {
    setOwn(found);
    if (Object.keys(found).length === 0) return true;
    setAttempt((a) => a + 1);
    return false;
  };
  return { errors, touch, check };
}
