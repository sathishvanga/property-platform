import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { ApiError, errorText, fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate } from "@/lib/format";
import { Button, Card, CheckboxField, FormError, LoadError, Spinner, TextField, useToast } from "@/ui";
import { RENT_KEY } from "./queries";

type Settings = components["schemas"]["ReminderSettingsOut"];
type Problems = Record<string, string | undefined>;

export const REMINDER_SETTINGS_KEY = [...RENT_KEY, "reminder-settings"];
// Spec 6b and the plan's limits: the server checks the same.
const LIMITS = {
  before_days: { low: 1, high: 14 },
  after_days: { low: 1, high: 29 },
  final_days: { low: 2, high: 30 },
} as const;
const ORDER_MESSAGE = "The last reminder must come later than the first one after the due date";

const CHANGED_MESSAGE = "These settings have changed since you opened them. Cancel and open them again.";

async function loadSettings(): Promise<Settings> {
  return unwrap(await api.GET("/api/v1/rent/reminder-settings"));
}

function sameSettings(a: Settings, b: Settings): boolean {
  return a.enabled === b.enabled && a.before_days === b.before_days && a.after_days === b.after_days && a.final_days === b.final_days;
}

function days(text: string): number | null {
  return /^\d{1,2}$/.test(text.trim()) ? Number(text.trim()) : null;
}

function rangeProblem(field: keyof typeof LIMITS, text: string): string | undefined {
  const { low, high } = LIMITS[field];
  const value = days(text);
  return value === null || value < low || value > high ? `Choose between ${low} and ${high} days` : undefined;
}

function dayCount(n: number): string {
  return n === 1 ? "1 day" : `${n} days`;
}

function describe(s: Settings): string {
  const timings =
    `${dayCount(s.before_days)} before rent is due, then ${dayCount(s.after_days)} ` +
    `and ${dayCount(s.final_days)} after it if it is not fully paid.`;
  return s.enabled
    ? `Tenants get an email and a notification ${timings} Emails never show amounts or dates.`
    : `Nothing is sent while reminders are off. Once they are on, tenants are reminded ${timings}`;
}

/** The workspace's rent reminders (spec 6b): off until the managing side turns them on. A failed
 * load shows an error, never "off". */
export function ReminderSettingsCard() {
  const query = useQuery({
    queryKey: REMINDER_SETTINGS_KEY,
    queryFn: loadSettings,
  });
  const [editing, setEditing] = useState(false);
  return (
    <Card title="Rent reminders">
      {query.isPending ? (
        <Spinner />
      ) : query.data === undefined ? (
        <LoadError error={query.error} thing="reminder setup" onRetry={() => void query.refetch()} />
      ) : editing ? (
        <ReminderForm settings={query.data} onDone={() => setEditing(false)} />
      ) : (
        <div className="space-y-2 text-sm text-body">
          <p className="font-semibold text-navy">
            {query.data.enabled ? `On since ${formatDate(query.data.enabled_on ?? "")}` : "Reminders are off"}
          </p>
          <p>{describe(query.data)}</p>
          <p>
            {query.data.enabled
              ? "When a payment is late, one notification in the app goes to the person who set up rent tracking for that tenancy, or to everyone who manages rent if that person no longer does."
              : "No late payment alerts are sent while reminders are off."}{" "}
            Reminders can be paused for one tenancy on its rent page.
          </p>
          {query.isError && (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p role="alert" className="font-medium text-red-700">
                {errorText(query.error, "Couldn't load the latest reminder settings.")} What is shown may be out of date.
              </p>
              <Button variant="secondary" onClick={() => void query.refetch()}>
                Retry
              </Button>
            </div>
          )}
          <Button variant="secondary" onClick={() => setEditing(true)}>
            Change reminders
          </Button>
        </div>
      )}
    </Card>
  );
}

/** Mounted only while editing: starts from the settings once and is never refilled. A failed
 * save keeps what was typed.
 *
 * A save replaces every setting, the switch included, so it first reads the current ones and is
 * refused if they are no longer what the form started from: an out-of-date form must not turn
 * reminders off. It is sent at once even when the browser reports itself offline, so that it
 * fails instead of pausing. */
function ReminderForm({ settings, onDone }: { settings: Settings; onDone: () => void }) {
  const [openedWith] = useState(settings);
  const [enabled, setEnabled] = useState(settings.enabled);
  const [before, setBefore] = useState(String(settings.before_days));
  const [after, setAfter] = useState(String(settings.after_days));
  const [final, setFinal] = useState(String(settings.final_days));
  const [problems, setProblems] = useState<Problems>({});
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () => {
      const current = await loadSettings();
      if (!sameSettings(current, openedWith)) {
        queryClient.setQueryData(REMINDER_SETTINGS_KEY, current);
        throw new ApiError({ type: "conflict", title: "Conflict", status: 409, detail: CHANGED_MESSAGE });
      }
      return unwrap(
        await api.PUT("/api/v1/rent/reminder-settings", {
          body: { enabled, before_days: days(before), after_days: days(after), final_days: days(final) },
        }),
      );
    },
    onSuccess: async (saved) => {
      // A load still in flight would put the old settings back.
      await queryClient.cancelQueries({ queryKey: REMINDER_SETTINGS_KEY });
      queryClient.setQueryData(REMINDER_SETTINGS_KEY, saved);
      toast.show(saved.enabled ? "Reminder settings saved" : "Reminder settings saved. Reminders are off");
      onDone();
    },
    // A lost response may hide a save that succeeded. Not awaited: the message must not wait.
    onError: () => void queryClient.invalidateQueries({ queryKey: REMINDER_SETTINGS_KEY }),
  });
  const server = fieldErrors(save.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <form
      noValidate
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        const next: Problems = {
          before_days: rangeProblem("before_days", before),
          after_days: rangeProblem("after_days", after),
          final_days: rangeProblem("final_days", final),
        };
        if (!next.after_days && !next.final_days && (days(final) ?? 0) <= (days(after) ?? 0)) next.final_days = ORDER_MESSAGE;
        setProblems(next);
        if (Object.values(next).every((v) => v === undefined)) save.mutate();
      }}
    >
      <CheckboxField
        label="Send rent reminders to tenants"
        name="enabled"
        checked={enabled}
        onChange={setEnabled}
        hint="Only for tracked, active tenancies. Turning reminders on sends nothing for rent that was due before today."
      />
      <TextField label="Days before the due date" name="before_days" value={before} onChange={setBefore} inputMode="numeric" required error={shown("before_days")} />
      <TextField label="Days after the due date" name="after_days" value={after} onChange={setAfter} inputMode="numeric" required error={shown("after_days")} />
      <TextField label="Days after the due date, last reminder" name="final_days" value={final} onChange={setFinal} inputMode="numeric" required error={shown("final_days")} />
      <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the reminder settings" />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" disabled={save.isPending} onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" loading={save.isPending}>
          Save reminders
        </Button>
      </div>
    </form>
  );
}
