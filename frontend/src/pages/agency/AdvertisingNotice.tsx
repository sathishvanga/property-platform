import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, FormError, Notice, TAP_TARGET, useToast } from "@/ui";
import { useAskForReview, useGettingStarted, useWorkspace } from "./queries";

const SETTINGS = "inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface";
const LEAD = "font-semibold text-navy";

/** Why the workspace's listings are not on the public site yet (spec 9.3, 9.8). Only people who
 * manage the workspace see it: nobody else can act on it. Used on Home and the Listings pages. */
export function AdvertisingNotice() {
  const { activeMembership, can } = useAuth();
  const selfManaged = useSelfManaged();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const state = activeMembership?.advertising_status;
  // A suspended workspace has its own banner on every page; this notice would only add noise.
  const show = can("workspace.manage") && activeMembership?.agency_status !== "suspended" && (state === "waiting" || state === "refused");
  const refused = show && state === "refused";
  const workspace = useWorkspace(refused);
  const steps = useGettingStarted(show && state === "waiting" && !selfManaged);
  // A refusal is shown in the notice, where it stays to be read, in the API's own words.
  const ask = useAskForReview({ onSuccess: () => toast.show("Review requested") });
  if (!show) return null;

  if (!refused) {
    const detailsLeft = steps.data?.steps.some((s) => s.key === "details" && !s.done) ?? false;
    return (
      <Notice
        label="Advertising"
        icon="clock"
        actions={detailsLeft && <Link to="/settings/agency" className={SETTINGS}>Complete your agency details</Link>}
      >
        {selfManaged ? (
          <p>
            <strong className={LEAD}>Waiting for review.</strong> Your workspace can be used now. Your listings are off the public site until we have looked at it. We will email you.
          </p>
        ) : (
          <p>
            <strong className={LEAD}>Waiting for review.</strong> Your agency can be used now. Listings can be published once we have looked at your agency. We will email you.
          </p>
        )}
      </Notice>
    );
  }

  const note = workspace.data?.details?.advertising_note;
  return (
    <Notice
      tone="attention"
      label="Advertising"
      icon="alert"
      actions={
        <>
          <Button loading={ask.isPending} onClick={() => sendOnce(ask)}>
            Ask for another review
          </Button>
          <Link to="/settings/agency" className={SETTINGS}>{selfManaged ? "Open workspace settings" : "Open agency settings"}</Link>
        </>
      }
    >
      <p>
        <strong className={LEAD}>{selfManaged ? "Your listings cannot be advertised yet." : "Your agency cannot advertise yet."}</strong>
      </p>
      {note && <p>Reason: {note}</p>}
      {workspace.error && (
        <p>
          The reason could not be loaded.{" "}
          <button type="button" className={`${TAP_TARGET} font-semibold text-primary-dark underline`} onClick={() => void workspace.refetch()}>
            Try again
          </button>
        </p>
      )}
      <FormError error={ask.error} fallback="Could not ask for a review. Please try again." />
    </Notice>
  );
}
