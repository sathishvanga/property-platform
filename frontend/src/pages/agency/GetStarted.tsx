import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { Icon } from "@/layout/Icon";
import { useSendOnce } from "@/lib/useSendOnce";
import { focusPageHeading } from "@/pages/properties/focus";
import { Button, Dialog, FormError, LoadError, PageHeader, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { useDismissGettingStarted, useGettingStarted } from "./queries";

/** The API sends the keys in order; the words and where each step is done live here (spec 9.3). */
export const STEPS: Record<string, { label: string; to: string }> = {
  details: { label: "Complete your agency details", to: "/settings/agency" },
  team: { label: "Invite your team", to: "/people?tab=team" },
  landlord: { label: "Add a landlord", to: "/people?tab=landlords" },
  property: { label: "Add a property", to: "/properties/new" },
  tenancy: { label: "Create a tenancy and invite the tenant", to: "/tenancies" },
  listing: { label: "Publish a listing", to: "/listings" },
};

type Step = { key: string; done: boolean };

const doneCount = (steps: Step[]) => steps.filter((s) => s.done).length;

/** "2 of 6 done" with a bar under it. The bar only repeats the words, so it is hidden from screen readers. */
function Progress({ steps }: { steps: Step[] }) {
  const done = doneCount(steps);
  const all = steps.length > 0 && done === steps.length;
  return (
    <div>
      <p className="text-sm text-body">{all ? "Everything is set up." : `${done} of ${steps.length} done`}</p>
      <div aria-hidden className="mt-2 h-2 w-full rounded-full bg-surface">
        <div className={`h-2 rounded-full ${all ? "bg-success" : "bg-primary"}`} style={{ width: `${steps.length ? (done / steps.length) * 100 : 0}%` }} />
      </div>
    </div>
  );
}

/** One row a step: a tick or an empty circle, the step as a link, and "Done" in words once it is.
 * The whole row is the link's target; the link's name stays the step alone. */
function StepList({ steps }: { steps: Step[] }) {
  return (
    <ul className="mt-3 divide-y divide-surface border-t border-surface">
      {steps.map((s) => {
        const step = STEPS[s.key] ?? { label: s.key, to: "/home" };
        return (
          <li key={s.key} className="relative flex min-h-12 items-center gap-3 px-1 py-2 hover:bg-surface">
            <span
              aria-hidden
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border ${s.done ? "border-success bg-green-50 text-success" : "border-line bg-white"}`}
            >
              {s.done && <Icon name="check" className="h-3.5 w-3.5" />}
            </span>
            <Link
              to={step.to}
              className={`min-w-0 flex-1 text-sm font-semibold after:absolute after:inset-0 focus:outline-none focus-visible:after:rounded-lg focus-visible:after:ring-2 focus-visible:after:ring-primary/40 ${s.done ? "text-body" : "text-navy"}`}
            >
              {step.label}
            </Link>
            {s.done ? <span className="shrink-0 text-xs font-semibold text-success">Done</span> : <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-body" />}
          </li>
        );
      })}
    </ul>
  );
}

/** The card on Home: there until it is hidden or every step is done (spec 9.3). It is not shown
 * in a suspended workspace: no step can be done there, and the banner already says why (D68). */
export function GetStartedCard() {
  const { can, activeMembership } = useAuth();
  const sendOnce = useSendOnce();
  const shown = can("workspace.manage") && activeMembership?.agency_status !== "suspended";
  const list = useGettingStarted(shown);
  const [confirming, setConfirming] = useState(false);
  const close = () => setConfirming(false);
  const dismiss = useDismissGettingStarted({
    onSuccess: () => {
      close();
      // The card and its button are gone: focus goes to the page's heading, not nowhere.
      focusPageHeading();
    },
  });
  const steps = list.data?.steps ?? [];
  // A card that is not needed, or could not be read, leaves Home as it was: the page in the menu says why.
  if (!shown || !list.data || list.data.dismissed || steps.length === 0 || doneCount(steps) === steps.length) return null;
  return (
    <section aria-labelledby="get-started-card" className="min-w-0 rounded-card border border-line bg-white p-4 [overflow-wrap:anywhere]">
      <div className="flex items-start justify-between gap-3">
        <h2 id="get-started-card" className="pt-2 text-base font-semibold text-navy">Get started</h2>
        <Button
          variant="ghost"
          className="-mr-2 -mt-1 shrink-0"
          onClick={() => {
            dismiss.reset();
            setConfirming(true);
          }}
        >
          Hide this
        </Button>
      </div>
      <Progress steps={steps} />
      <StepList steps={steps} />
      <Dialog
        open={confirming}
        title="Hide this list?"
        onClose={dismiss.isPending ? () => {} : close}
        actions={
          <>
            <Button variant="secondary" disabled={dismiss.isPending} onClick={close}>
              Keep it
            </Button>
            <Button loading={dismiss.isPending} onClick={() => sendOnce(dismiss)}>
              Hide this
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          {/* A phone has no menu: there the list is on Profile, under Settings. */}
          <p>You can always find this list under Get started in the menu, or on your Profile on a phone.</p>
          <FormError error={dismiss.error} fallback="Could not hide the list. Please try again." />
        </div>
      </Dialog>
    </section>
  );
}

/** The same list as a page, always there (spec 9.3). */
export function GetStartedPage() {
  const { can } = useAuth();
  const allowed = can("workspace.manage");
  const list = useGettingStarted(allowed);
  if (!allowed) return <Forbidden />;
  const steps = list.data?.steps ?? [];
  return (
    <div className="space-y-4">
      <PageHeader title="Get started" subtitle="Each step is ticked when it is really done." />
      {list.isPending ? (
        <Spinner />
      ) : list.error ? (
        <LoadError error={list.error} thing="list" onRetry={() => void list.refetch()} />
      ) : (
        <section aria-label="Steps" className="min-w-0 rounded-card border border-line bg-white p-4 [overflow-wrap:anywhere]">
          <Progress steps={steps} />
          <StepList steps={steps} />
        </section>
      )}
    </div>
  );
}
