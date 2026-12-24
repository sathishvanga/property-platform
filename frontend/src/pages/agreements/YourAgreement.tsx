import { useState } from "react";
import { formatDate, formatDateTime } from "@/lib/format";
import { Badge, Button, Card, LoadError, Spinner } from "@/ui";
import { DownloadButton } from "./AgreementCard";
import { agreementStatus } from "./labels";
import { useTenancyAgreement, type AgreementOut } from "./queries";
import { UploadSignedDialog } from "./UploadDialog";

/** What the tenant should do now, in plain words (spec section 10). */
export function nextStep(a: AgreementOut): string {
  const me = a.signers.find((s) => s.is_me);
  if (a.status === "completed") return "Your agreement is complete. You can download the final signed copy.";
  if (a.status === "cancelled") return "This agreement was cancelled. The agent or landlord will tell you what happens next.";
  if (!me) return "The agent or landlord is preparing your agreement. We'll email you when it's ready to sign.";
  if (me.status === "correction_requested") return `Your signed copy needs a correction: ${me.correction_reason ?? ""}`.trim();
  if (me.status === "awaiting") return "Download the agreement, sign it the way the agent or landlord asked, then upload your signed copy.";
  if (me.status === "accepted") return "Your signed copy has been accepted. You'll be told when the agreement is complete.";
  return "We've received your signed copy. It is checked before the agreement is complete.";
}

function Body({ agreement }: { agreement: AgreementOut }) {
  const [uploading, setUploading] = useState(false);
  const me = agreement.signers.find((s) => s.is_me);
  const [text, tone] = agreementStatus(agreement.status, "tenant");
  const current = agreement.files.find((f) => f.is_current);
  const executed = agreement.files.find((f) => f.id === agreement.executed_file_id);
  // Their own only: the tenant may also be sent the executed copy, which can be another party's.
  const mine = agreement.files.filter((f) => f.kind === "signed" && me !== undefined && f.signer_id === me.id && !f.on_behalf).reverse();
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={tone}>{text}</Badge>
        {agreement.title && <span className="text-sm font-semibold text-navy">{agreement.title}</span>}
      </div>
      <p className="text-sm text-body">{nextStep(agreement)}</p>
      {agreement.signing_deadline && agreement.status !== "completed" && agreement.status !== "cancelled" && <p className="text-xs text-body">Please sign by {formatDate(agreement.signing_deadline)}.</p>}
      <div className="flex flex-wrap gap-2">
        {executed && <DownloadButton agreement={agreement} file={executed} label="the final signed agreement" />}
        {!executed && current && (
          <div className="flex items-center gap-2">
            <span className="text-sm text-navy">Version {current.version_no}{current.version_label ? ` (${current.version_label})` : ""}</span>
            <DownloadButton agreement={agreement} file={current} label="the agreement" />
          </div>
        )}
        {me?.can_upload && <Button onClick={() => setUploading(true)}>Upload signed copy</Button>}
      </div>
      {mine.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-semibold text-navy">Your uploads</h3>
          <ul className="space-y-1 text-xs text-body">
            {mine.map((f) => (
              <li key={f.id}>
                Received {formatDateTime(f.created_at)}: {f.display_filename}
                {f.scan_status === "infected" || f.scan_status === "failed" ? " (this file could not be accepted, please upload another)" : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
      {uploading && me && <UploadSignedDialog agreement={agreement} signer={me} onClose={() => setUploading(false)} />}
    </div>
  );
}

export function YourAgreement({ tenancyId, title = "Your agreement" }: { tenancyId: string; title?: string }) {
  const query = useTenancyAgreement(tenancyId);
  return (
    <Card title={title}>
      {query.isPending ? <Spinner /> : query.isError ? <LoadError error={query.error} thing="agreement" /> : <Body agreement={query.data} />}
    </Card>
  );
}
