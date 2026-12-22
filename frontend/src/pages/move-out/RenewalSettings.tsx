import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, Card, CheckboxField, FormError, LoadError, Spinner, TextField, useToast } from "@/ui";
import { RENEWAL_SETTINGS_KEY, useRenewalSettings, useSendOnce, type RenewalSettings } from "./queries";

const RANGE = "Choose between 14 and 180 days";

function SettingsForm({ settings }: { settings: RenewalSettings }) {
  const [enabled, setEnabled] = useState(settings.enabled);
  const [days, setDays] = useState(String(settings.lead_days));
  const [problem, setProblem] = useState<string | undefined>();
  const queryClient = useQueryClient();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const save = useMutation({
    networkMode: "always",
    mutationFn: async () => unwrap(await api.PUT("/api/v1/renewal-settings", { body: { enabled, lead_days: Number(days.trim()) } })),
    onSuccess: (saved) => {
      queryClient.setQueryData(RENEWAL_SETTINGS_KEY, saved);
      toast.show("Renewal reminders saved");
    },
  });
  const server = fieldErrors(save.error);
  return (
    <form
      noValidate
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        const value = /^\d{1,3}$/.test(days.trim()) ? Number(days.trim()) : null;
        const next = value === null || value < 14 || value > 180 ? RANGE : undefined;
        setProblem(next);
        if (!next) sendOnce(save);
      }}
    >
      <p className="text-sm text-body">
        Before a fixed term ends, the people who manage tenancies, the landlords and the tenants get one reminder in the app and by email. No
        reminder is sent once a renewal is started or a last day is recorded.
      </p>
      <CheckboxField label="Send renewal reminders" name="enabled" checked={enabled} onChange={setEnabled} />
      <TextField
        label="Days before the fixed term ends"
        name="lead_days"
        value={days}
        onChange={setDays}
        inputMode="numeric"
        maxLength={3}
        hint="From 14 to 180 days"
        error={problem ?? server.lead_days}
      />
      <FormError error={Object.keys(server).length ? null : save.error} fallback="Could not save the renewal reminders" />
      <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>
        Save
      </Button>
    </form>
  );
}

/** Spec 9, D5: on by default, 60 days before the fixed end. A failed load shows an error, never "off". */
export function RenewalSettingsCard() {
  const query = useRenewalSettings();
  return (
    <Card title="Renewal reminders">
      {query.isPending ? (
        <Spinner />
      ) : query.data === undefined ? (
        <LoadError error={query.error} thing="renewal reminder setup" onRetry={() => void query.refetch()} />
      ) : (
        <SettingsForm settings={query.data} />
      )}
    </Card>
  );
}
