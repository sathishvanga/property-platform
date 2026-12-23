import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Workspace } from "@/api/client";
import { fieldErrors, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { useSendOnce } from "@/lib/useSendOnce";
import { Badge, Button, Card, Dialog, FormError, LoadError, PageHeader, Spinner, TextField, useFocusFirstError, useToast, type BadgeTone } from "@/ui";
import { Forbidden } from "../Forbidden";
import { AgencyFields } from "./AgencyFields";
import { validateAgency, validateNames, valuesFromWorkspace, workspaceChanges, type AgencyValues, type WorkspaceChanges } from "./agencyForm";
import { useAskForReview, useSaveWorkspace, useWorkspace } from "./queries";

/** The advertising state in words (spec 5.2, 9.6). The colour only supports the words. */
export const ADVERTISING_WORDS: Record<string, { words: string; tone: BadgeTone }> = {
  waiting: { words: "Waiting for review", tone: "amber" },
  approved: { words: "Can advertise", tone: "green" },
  refused: { words: "Cannot advertise", tone: "red" },
};
const STATED_NOTE = "These details are shown on your public listings as stated by you. Property Platform does not check them.";
/** The one name on listings that needs no look (spec D9), compared as the API compares it. */
const isDefaultLabel = (label: string) => label.trim().toLowerCase() === "private landlord";

/** What the state means for the workspace's listings, in one line. */
function meaning(workspace: Workspace): string | null {
  const state = workspace.advertising_status;
  if (workspace.status === "suspended") return "Listings are off the public site while the workspace is suspended.";
  if (state === "waiting") {
    return workspace.kind === "agency"
      ? "Listings can be published once we have looked at your agency. We will email you."
      : "The name shown on your listings is being looked at. Your listings are off the public site until then.";
  }
  if (state === "refused") return "When you have put it right, ask for another review.";
  return "Published listings are shown on the public site.";
}

/** Spec 9.6: the settings of the workspace that is open. An agency's admin edits its names,
 * contact details and what it states on its listings; the owner of a self-managed workspace
 * edits its two names. Nobody else can open the page. */
export function AgencySettings() {
  const { can } = useAuth();
  const selfManaged = useSelfManaged();
  const allowed = can("workspace.manage");
  const workspace = useWorkspace(allowed);
  if (!allowed) return <Forbidden />;
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <PageHeader title={selfManaged ? "Workspace settings" : "Agency settings"} />
      {workspace.isPending ? (
        <Spinner />
      ) : workspace.error ? (
        <LoadError error={workspace.error} thing="page" onRetry={() => void workspace.refetch()} />
      ) : (
        <>
          <AdvertisingCard workspace={workspace.data} />
          <SettingsForm workspace={workspace.data} />
        </>
      )}
    </div>
  );
}

/** Whether the workspace can advertise, why not when it cannot, and the way to ask again. */
function AdvertisingCard({ workspace }: { workspace: Workspace }) {
  const toast = useToast();
  const sendOnce = useSendOnce();
  const ask = useAskForReview({ onSuccess: () => toast.show("Review requested") });
  const state = workspace.advertising_status;
  const refused = state === "refused";
  const shown = ADVERTISING_WORDS[state];
  const note = workspace.details?.advertising_note;
  const line = meaning(workspace);
  return (
    <Card title="Advertising">
      <div className="space-y-2">
        <p>
          <Badge tone={shown?.tone ?? "gray"}>{shown?.words ?? state}</Badge>
        </p>
        {refused && note && <p className="text-sm text-navy">Reason: {note}</p>}
        {line && <p className="text-sm text-body">{line}</p>}
        {refused && (
          <>
            <FormError error={ask.error} fallback="Could not ask for a review. Please try again." />
            <Button variant="secondary" className="w-full md:w-auto" loading={ask.isPending} onClick={() => sendOnce(ask)}>
              Ask for another review
            </Button>
          </>
        )}
      </div>
    </Card>
  );
}

const without = (all: FieldErrors, keys: string[]) => Object.fromEntries(Object.entries(all).filter(([k]) => !keys.includes(k)));

function SettingsForm({ workspace }: { workspace: Workspace }) {
  const agency = workspace.kind === "agency";
  const toast = useToast();
  const sendOnce = useSendOnce();
  const formRef = useRef<HTMLFormElement>(null);
  // What the form was filled from. Only what the person changed since is sent, so a save never
  // puts back a field somebody else changed in the meantime.
  const [saved, setSaved] = useState(workspace);
  const [values, setValues] = useState<AgencyValues>(() => valuesFromWorkspace(workspace));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  // Fields changed since the last answer: their message from the API no longer describes them.
  const [changed, setChanged] = useState<string[]>([]);
  const [attempt, setAttempt] = useState(0);
  const [confirming, setConfirming] = useState<WorkspaceChanges | null>(null);
  useFocusFirstError(formRef, attempt);

  const save = useSaveWorkspace({
    onSuccess: (now) => {
      // The form shows what was stored: the API tidies a postcode and an email.
      setSaved(now);
      setValues(valuesFromWorkspace(now));
      setConfirming(null);
      toast.show("Saved");
    },
  });
  // A refusal is shown in the form, with focus on the first field it names.
  useEffect(() => {
    if (!save.error) return;
    setConfirming(null);
    setAttempt((a) => a + 1);
  }, [save.error]);

  const errors: FieldErrors = { ...without(fieldErrors(save.error), changed), ...clientErrors };
  const set = (key: keyof AgencyValues, value: string) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    // A message goes as soon as the person starts to put the field right.
    setClientErrors((prev) => without(prev, [key]));
    setChanged((prev) => (prev.includes(key) ? prev : [...prev, key]));
  };
  const send = (changes: WorkspaceChanges) => {
    setChanged([]);
    sendOnce(save, changes);
  };
  const busy = save.isPending;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const found = agency ? validateAgency(values, { terms: null }) : validateNames(values);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    const changes = workspaceChanges(values, saved);
    if (Object.keys(changes).length === 0) {
      save.reset();
      toast.show("Nothing has changed");
      return;
    }
    // A new name on live listings is looked at again (spec D11); an owner going back to the
    // default name is not, and a workspace that is not advertising has nothing to lose.
    const label = changes.public_label;
    if (label != null && workspace.advertising_status === "approved" && (agency || !isDefaultLabel(label))) {
      setConfirming(changes);
      return;
    }
    send(changes);
  };
  const keep = () => setConfirming(null);

  return (
    <>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        {agency ? (
          <AgencyFields values={values} errors={errors} onChange={set} title="Your agency" intro={null} note={STATED_NOTE} />
        ) : (
          <Card title="Your workspace">
            <div className="space-y-3">
              <TextField
                label="Workspace name"
                name="name"
                value={values.name}
                onChange={(v) => set("name", v)}
                error={errors.name}
                maxLength={120}
                hint="For you and people you add as co-owners. Listings, applicants and tenants see the name shown on listings."
                required
              />
              <TextField
                label="Name shown on listings"
                name="public_label"
                value={values.public_label}
                onChange={(v) => set("public_label", v)}
                error={errors.public_label}
                maxLength={80}
                hint="Applicants see this instead of your name."
                required
              />
            </div>
          </Card>
        )}
        <FormError error={save.error} fallback="Could not save your changes. Please try again." />
        <Button type="submit" className="w-full md:w-auto" loading={busy && !confirming}>
          Save changes
        </Button>
      </form>
      {confirming && (
        <Dialog
          open
          title="Change the name on your listings?"
          onClose={busy ? () => {} : keep}
          actions={
            <>
              <Button variant="secondary" disabled={busy} onClick={keep}>
                Keep the current name
              </Button>
              <Button loading={busy} onClick={() => send(confirming)}>
                Change name
              </Button>
            </>
          }
        >
          <div className="space-y-2">
            <p>Your listings will come off the public site until we have looked at the new name.</p>
            {!agency && <p>Changing it back to Private landlord puts your listings back at once.</p>}
          </div>
        </Dialog>
      )}
    </>
  );
}
