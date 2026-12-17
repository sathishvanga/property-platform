import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, FormError, SelectField, TextArea } from "@/ui";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { MAX_TEXT, issueStatusLabel } from "../cases/labels";
import type { Issue } from "./queries";

/** "Add an update" for updaters (with "Change status to") and "Add a comment" for tenants. */
export function IssueComposer({ issue, onPosted }: { issue: Issue; onPosted: () => Promise<void> }) {
  const updater = issue.can_update;
  const [body, setBody] = useState("");
  const [status, setStatus] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [missing, setMissing] = useState(false);
  const [posted, setPosted] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const resolving = status === "resolved";
  const post = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/issues/{issue_id}/updates", {
          params: { path: { issue_id: issue.id } },
          body: { body, status: (status || null) as Issue["status"] | null, file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setStatus("");
      setUploads([]);
      setMissing(false);
      setPosted(true);
      box.current?.focus();
      await onPosted();
    },
  });
  const errors = fieldErrors(post.error);
  const label = resolving ? "What was done to resolve it?" : updater ? "Add an update" : "Add a comment";
  return (
    <form
      noValidate
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (body.trim() === "" && (resolving || !status)) {
          setMissing(true);
          return;
        }
        post.mutate();
      }}
    >
      <TextArea
        label={label}
        name="body"
        value={body}
        onChange={(v) => {
          setBody(v);
          setPosted(false);
        }}
        inputRef={box}
        maxLength={MAX_TEXT}
        rows={3}
        required={resolving || !status}
        error={missing ? (resolving ? "Say what was done to resolve it" : "Enter your update") : errors.body}
      />
      {updater && (
        <SelectField
          label="Change status to"
          name="status"
          value={status}
          onChange={setStatus}
          options={[{ value: "", label: "No change" }, ...issue.allowed_statuses.map((s) => ({ value: s, label: issueStatusLabel(s) }))]}
          error={errors.status}
        />
      )}
      <EvidenceUploader
        label="Attach photos or files"
        uploads={uploads}
        onChange={setUploads}
        presign={async (file) =>
          unwrap(
            await api.POST("/api/v1/issues/{issue_id}/files/presign", {
              params: { path: { issue_id: issue.id } },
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
      <Button type="submit" loading={post.isPending} disabled={blocking(uploads)}>
        {updater ? "Post update" : "Post comment"}
      </Button>
    </form>
  );
}
