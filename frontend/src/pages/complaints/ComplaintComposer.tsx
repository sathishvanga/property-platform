import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, Dialog, FormError, SelectField, TextArea } from "@/ui";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { MAX_TEXT } from "../cases/labels";
import type { Complaint } from "./queries";

type Kind = "response" | "internal_note" | "comment";

const KINDS = [
  { value: "internal_note", label: "Internal note" },
  { value: "response", label: "Response to the tenant" },
];

/** The managing side chooses "Response to the tenant" or "Internal note" (default); a response asks
 * to confirm first. The complainant adds to their complaint while it is open. */
export function ComplaintComposer({ complaint, onPosted }: { complaint: Complaint; onPosted: () => Promise<void> }) {
  const manage = complaint.can_manage;
  const [kind, setKind] = useState<Kind>(manage ? "internal_note" : "comment");
  const [body, setBody] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [missing, setMissing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [posted, setPosted] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  // After a post (including a confirmed response, whose dialog restores focus on close) focus returns to the text box.
  useEffect(() => {
    if (posted) box.current?.focus();
  }, [posted]);
  const post = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/complaints/{complaint_id}/updates", {
          params: { path: { complaint_id: complaint.id } },
          body: { kind, body, file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setUploads([]);
      setMissing(false);
      setConfirming(false);
      setPosted(true);
      await onPosted();
    },
  });
  const errors = fieldErrors(post.error);
  return (
    <form
      noValidate
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (body.trim() === "") setMissing(true);
        else if (kind === "response") setConfirming(true);
        else post.mutate();
      }}
    >
      {manage && <SelectField label="Type" name="kind" value={kind} onChange={(v) => setKind(v as Kind)} options={KINDS} />}
      <TextArea
        label={manage ? (kind === "response" ? "Response to the tenant" : "Internal note") : "Add to your complaint"}
        name="body"
        value={body}
        onChange={(v) => {
          setBody(v);
          setPosted(false);
        }}
        inputRef={box}
        maxLength={MAX_TEXT}
        rows={3}
        required
        error={missing ? "Enter some text" : errors.body}
      />
      <EvidenceUploader
        label="Attach photos or files"
        uploads={uploads}
        onChange={setUploads}
        presign={async (file) =>
          unwrap(
            await api.POST("/api/v1/complaints/{complaint_id}/files/presign", {
              params: { path: { complaint_id: complaint.id } },
              body: { filename: file.name, size_bytes: file.size },
            }),
          )
        }
      />
      {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
      <FormError error={post.error && !errors.body && !errors.file_ids ? post.error : null} fallback="Could not post the update" />
      <p role="status" className="sr-only">
        {posted ? "Update posted" : ""}
      </p>
      {blocking(uploads) && (
        <p id="complaint-update-files-hint" className="text-sm text-body">
          Wait for your files to finish uploading, or remove any that failed, before you post.
        </p>
      )}
      <Button type="submit" loading={post.isPending && !confirming} disabled={blocking(uploads)} aria-describedby={blocking(uploads) ? "complaint-update-files-hint" : undefined}>
        {manage ? (kind === "response" ? "Send response" : "Add note") : "Add to your complaint"}
      </Button>
      <Dialog
        open={confirming}
        title="Send this response?"
        onClose={() => setConfirming(false)}
        actions={
          <>
            <Button type="button" variant="secondary" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
            <Button type="button" loading={post.isPending} onClick={() => post.mutate()}>
              Send response
            </Button>
          </>
        }
      >
        <p>The tenant will see this response.</p>
        {errors.body || errors.file_ids ? (
          <p role="alert" className="mt-2 rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
            {errors.body ?? errors.file_ids}
          </p>
        ) : (
          <div className="mt-2">
            <FormError error={post.error} fallback="Could not post the update" />
          </div>
        )}
      </Dialog>
    </form>
  );
}
