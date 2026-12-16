import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { s3Upload } from "@/pages/listings/upload";
import { Button, FormError, TextArea } from "@/ui";
import { MAX_BODY, MAX_FILES, fileProblem, sizeText } from "./labels";
import type { Attachment } from "./queries";

type Pending = { key: string; name: string; size: number; progress: number; attachment?: Attachment; error?: string };

/** Message box with "Attach files" (spec 7a, section 8): up to 5 PDF, JPEG or PNG files of at most 10 MB,
 * each uploaded and checked before the message is sent. */
export function Composer({ conversationId, onSent }: { conversationId: string; onSent: () => Promise<void> }) {
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<Pending[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const update = (key: string, change: Partial<Pending>) =>
    setFiles((current) => current.map((f) => (f.key === key ? { ...f, ...change } : f)));

  const upload = async (file: File, key: string) => {
    try {
      const presigned = unwrap(
        await api.POST("/api/v1/conversations/{conversation_id}/attachments/presign", {
          params: { path: { conversation_id: conversationId } },
          body: { filename: file.name, size_bytes: file.size },
        }),
      );
      await s3Upload.post(presigned.upload, file, (progress) => update(key, { progress }));
      const attachment = unwrap(
        await api.POST("/api/v1/conversations/{conversation_id}/attachments/{attachment_id}/confirm", {
          params: { path: { conversation_id: conversationId, attachment_id: presigned.attachment_id } },
        }),
      );
      update(key, { attachment, progress: 100 });
    } catch (e) {
      const issues = Object.values(fieldErrors(e));
      update(key, { error: issues[0] ?? errorText(e, "The file could not be uploaded") });
    }
  };

  const choose = (list: FileList | null) => {
    const chosen = Array.from(list ?? []);
    const found: string[] = [];
    const room = MAX_FILES - files.length;
    if (chosen.length > room) found.push("You can attach up to 5 files to a message");
    const accepted = chosen.slice(0, Math.max(room, 0)).filter((f) => {
      const problem = fileProblem(f);
      if (problem) found.push(problem);
      return !problem;
    });
    setProblems(found);
    const added = accepted.map((f) => ({ key: `${f.name}-${f.size}-${Math.random()}`, name: f.name, size: f.size, progress: 0 }));
    setFiles((current) => [...current, ...added]);
    accepted.forEach((f, i) => void upload(f, added[i].key));
    if (input.current) input.current.value = "";
  };

  const send = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/conversations/{conversation_id}/messages", {
          params: { path: { conversation_id: conversationId } },
          body: { body, attachment_ids: files.flatMap((f) => (f.attachment ? [f.attachment.id] : [])) },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setFiles([]);
      setProblems([]);
      await onSent();
    },
  });
  const uploading = files.some((f) => !f.attachment && !f.error);
  const errors = fieldErrors(send.error);

  return (
    <form
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        send.mutate();
      }}
    >
      <TextArea label="Your message" name="body" value={body} onChange={setBody} maxLength={MAX_BODY} rows={3} error={errors.body} />
      {files.length > 0 && (
        <ul aria-label="Attached files" className="space-y-1 text-sm">
          {files.map((f) => (
            <li key={f.key} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2">
              <span className="min-w-0">
                <span className="block truncate font-semibold text-navy">{f.name}</span>
                <span className="block text-xs text-body">
                  {f.error ?? (f.attachment ? (f.attachment.scan_status === "pending" ? "Checking file" : f.attachment.scan_status === "clean" ? `Ready · ${sizeText(f.size)}` : "This file could not be accepted") : `Uploading ${f.progress}%`)}
                </span>
              </span>
              <button type="button" className="text-xs font-semibold text-primary" onClick={() => setFiles((c) => c.filter((x) => x.key !== f.key))} aria-label={`Remove ${f.name}`}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {problems.length > 0 && (
        <ul role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {errors.attachment_ids && <p role="alert" className="text-sm text-red-700">{errors.attachment_ids}</p>}
      <FormError error={send.error && !errors.attachment_ids && !errors.body ? send.error : null} fallback="Could not send the message" />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="cursor-pointer text-sm font-semibold text-primary">
          Attach files
          <input
            ref={input}
            type="file"
            multiple
            accept="application/pdf,image/jpeg,image/png"
            className="sr-only"
            disabled={files.length >= MAX_FILES}
            onChange={(e) => choose(e.target.files)}
          />
        </label>
        <Button type="submit" loading={send.isPending} disabled={uploading || body.trim() === ""}>
          Send
        </Button>
      </div>
    </form>
  );
}
