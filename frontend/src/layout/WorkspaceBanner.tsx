import { useAuth } from "@/auth/AuthProvider";
import { useWorkspace } from "@/pages/agency/queries";
import { Notice } from "@/ui";

/** Shown on every page of a suspended workspace, to every role (spec 9.8). The reason and how to
 * reach support are for the people who manage the workspace; everyone else reads the first line. */
export function WorkspaceBanner() {
  const { me, activeMembership, can } = useAuth();
  const suspended = activeMembership?.agency_status === "suspended";
  const manages = can("workspace.manage");
  const workspace = useWorkspace(suspended && manages);
  if (!suspended) return null;
  const reason = workspace.data?.details?.suspension_note;
  const support = me?.support_email;
  return (
    <div className="mx-auto w-full max-w-5xl px-5 pb-4 pt-2 md:px-8 print:hidden">
      <Notice tone="serious" icon="alert" label="Workspace suspended">
        <p className="text-navy">
          <strong>This workspace is suspended.</strong> You can read your records but cannot change anything.
        </p>
        {manages && reason && <p>Reason: {reason}</p>}
        {manages && workspace.isError && (
          <p>
            The reason could not be loaded.{" "}
            {/* 44 pixels tall by making its own line taller: the support address is a link on the
                very next line, so this one must not reach over it. */}
            <button type="button" className="inline-flex min-h-11 items-center font-semibold text-primary-dark underline" onClick={() => void workspace.refetch()}>
              Try again
            </button>
          </p>
        )}
        {manages && (
          <p>
            {support ? (
              <>
                Contact support: <a className="font-semibold text-primary-dark underline" href={`mailto:${support}`}>{support}</a>
              </>
            ) : (
              "Contact support."
            )}
          </p>
        )}
      </Notice>
    </div>
  );
}
