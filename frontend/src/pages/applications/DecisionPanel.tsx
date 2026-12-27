import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { focusPageHeading } from "@/pages/properties/focus";
import { Button, Card, Dialog, KeyValue, TextArea, useFocusFirstError, useToast } from "@/ui";

type ApplicationOut = components["schemas"]["ApplicationOut"];
const OPEN = new Set(["submitted", "under_review"]);

export function DecisionPanel({ application }: { application: ApplicationOut }) {
  const { can } = useAuth();
  const selfManaged = useSelfManaged();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [dialog, setDialog] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | undefined>();
  const [attempt, setAttempt] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  useFocusFirstError(formRef, attempt);
  const open = OPEN.has(application.status);
  const missing = application.missing_checks;

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["application", application.id] });
    await queryClient.invalidateQueries({ queryKey: ["applications"] });
  };

  const approve = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/applications/{application_id}/approve", { params: { path: { application_id: application.id } } })),
    onSuccess: async () => {
      setDialog(null);
      await refresh();
      toast.show("Application approved. A draft tenancy has been created.");
      focusPageHeading();
    },
  });

  const reject = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/applications/{application_id}/reject", {
          params: { path: { application_id: application.id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async (rejected) => {
      queryClient.setQueryData(["application", application.id], rejected);
      setDialog(null);
      setReason("");
      await refresh();
      toast.show("Application rejected");
      focusPageHeading();
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const close = () => {
    approve.reset();
    reject.reset();
    setReasonError(undefined);
    setDialog(null);
  };

  const submitReject = (e: FormEvent) => {
    e.preventDefault();
    if (!reason.trim()) {
      setReasonError(
        selfManaged
          ? "Enter the reason for rejecting. Only you and the property's landlords see it."
          : "Enter the reason for rejecting. Only your agency and the landlord see it.",
      );
      setAttempt((a) => a + 1);
      return;
    }
    setReasonError(undefined);
    reject.mutate();
  };

  return (
    <Card title="Decision">
      {application.decision ? (
        <KeyValue
          rows={[
            { label: "Decided on", value: formatDate(application.decision.decided_at) },
            { label: "Decided by", value: application.decision.decided_by_name ?? "-" },
            ...(application.decision.reason ? [{ label: "Reason (internal)", value: application.decision.reason }] : []),
          ]}
        />
      ) : open && application.can_decide ? (
        <>
          {missing.length > 0 && (
            <p className="mb-3 text-sm text-body">
              <strong className="text-navy">{`${missing.join(" and ")} must be recorded before you can approve.`}</strong>{" "}
              {application.can_review ? "Record the result under People and checks below." : "The agency records it, and we will tell you when it is done."}
            </p>
          )}
          <div className="flex flex-col gap-2 md:flex-row">
            {missing.length === 0 && <Button onClick={() => setDialog("approve")}>Approve</Button>}
            <Button variant="destructive" onClick={() => setDialog("reject")}>Reject</Button>
          </div>
        </>
      ) : open ? (
        <p className="text-sm text-body">Waiting for a decision from whoever holds approval authority for this property.</p>
      ) : (
        <p className="text-sm text-body">No decision was needed.</p>
      )}
      {application.tenancy_id && can("tenancies.manage") && (
        <Link to={`/tenancies/${application.tenancy_id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          View draft tenancy
        </Link>
      )}

      <Dialog
        open={dialog === "approve"}
        title="Approve this application?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button loading={approve.isPending} onClick={() => approve.mutate()}>Approve application</Button>
          </>
        }
      >
        <p>
          A draft tenancy will be created for the applicants, starting on {formatDate(application.move_in_date)}, and the listing will stop
          accepting new applications. Other open applications stay open until they are decided.
        </p>
        {approve.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(approve.error, "Could not approve the application")}
          </p>
        )}
      </Dialog>

      <Dialog open={dialog === "reject"} form title="Reject this application?" onClose={close}>
        <form ref={formRef} noValidate onSubmit={submitReject} className="space-y-3">
          <p>The applicant will see that their application was unsuccessful. They won't see your reason.</p>
          <TextArea label="Reason (internal)" name="reason" value={reason} onChange={setReason} maxLength={2000} rows={4} error={reasonError} required />
          {reject.error != null && (
            <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
              {errorText(reject.error, "Could not reject the application")}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
            <Button type="submit" variant="destructive" loading={reject.isPending}>Reject application</Button>
          </div>
        </form>
      </Dialog>
    </Card>
  );
}
