import { useAuth } from "@/auth/AuthProvider";
import { publicPage } from "@/auth/workspace";
import { rescueFocus } from "@/lib/useFocusFallback";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, FormError, Notice, TAP_TARGET, useToast } from "@/ui";
import { useAcceptTerms, useWorkspace } from "./queries";

/** An agency an operator made has nobody's acceptance of the terms, so its admin is asked for it
 * on Home (spec 9.3, D88). It blocks nothing, and goes for every admin once one has accepted. */
export function TermsNotice() {
  const { me, activeMembership, can } = useAuth();
  const toast = useToast();
  const sendOnce = useSendOnce();
  // Nothing can be accepted in a suspended workspace, which has its own banner.
  const asks = can("workspace.manage") && activeMembership?.agency_kind === "agency" && activeMembership.agency_status !== "suspended";
  const workspace = useWorkspace(asks);
  const accept = useAcceptTerms({
    onSuccess: () => {
      toast.show("Terms of use accepted");
      rescueFocus();
    },
    onError: rescueFocus,
  });
  const details = workspace.data?.details;
  if (!asks || !details || details.terms_accepted_at) return null;
  return (
    <Notice
      label="Terms of use"
      icon="file"
      actions={
        <Button loading={accept.isPending} onClick={() => sendOnce(accept)}>
          Accept
        </Button>
      }
    >
      <p className="font-semibold text-navy">
        Please read and accept the{" "}
        <a href={publicPage(me, "/terms")} target="_blank" rel="noreferrer" className={`${TAP_TARGET} text-primary-dark underline`}>
          terms of use
        </a>
      </p>
      <FormError error={accept.error} fallback="Could not record that. Please try again." />
    </Notice>
  );
}
