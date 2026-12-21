import { useRef, useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { s3Upload } from "@/pages/listings/upload";
import { sizeText } from "@/pages/messages/labels";
import { ACCEPT, MAX_FILES, fileProblem } from "./labels";

type FileOut = components["schemas"]["FileOut"];
type Presigned = components["schemas"]["EvidencePresignOut"];
export type Upload = { key: string; name: string; size: number; progress: number; file?: FileOut; error?: string };

const NOT_ACCEPTED = "This file could not be accepted";

function statusText(u: Upload, detail: boolean): string {
  if (u.error) return u.error;
  if (!u.file) return detail ? `Uploading ${u.progress}%` : "Uploading";
  if (u.file.scan_status === "pending") return "Checking file";
  if (u.file.scan_status === "clean") return detail ? `Ready · ${sizeText(u.file.size_bytes)}` : "Ready";
  return NOT_ACCEPTED;
}

/** Ids of the files that can go with the report or update: confirmed and not refused. */
export function readyIds(uploads: Upload[]): string[] {
  return uploads.flatMap((u) => (u.file && (u.file.scan_status === "clean" || u.file.scan_status === "pending") ? [u.file.id] : []));
}

/** True while a file is still uploading, failed or was refused: the form waits or asks to remove it. */
export function blocking(uploads: Upload[]): boolean {
  return uploads.some((u) => !u.file || (u.file !== undefined && u.file.scan_status !== "clean" && u.file.scan_status !== "pending"));
}

/** "Photos or files" (spec 8a, section 11): up to 5 photos or PDFs (or `maxFiles`), each uploaded straight to storage
 * with progress, then confirmed (cleaned and checked) before the form is sent. Works from a phone camera. */
export function EvidenceUploader({
  label,
  hint,
  uploads,
  onChange,
  presign,
  disabled = false,
  maxFiles = MAX_FILES,
  batchMessage = "You can attach up to 5 files at a time",
}: {
  label: string;
  hint?: string;
  uploads: Upload[];
  onChange: (change: (current: Upload[]) => Upload[]) => void;
  presign: (file: File) => Promise<Presigned>;
  disabled?: boolean;
  /** How many files the list may hold at once, and what to say past it (spec 8b, section 8). */
  maxFiles?: number;
  batchMessage?: string;
}) {
  const [problems, setProblems] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const update = (key: string, change: Partial<Upload>) => onChange((current) => current.map((u) => (u.key === key ? { ...u, ...change } : u)));

  const upload = async (file: File, key: string) => {
    try {
      const presigned = await presign(file);
      await s3Upload.post(presigned.upload, file, (progress) => update(key, { progress }));
      const out = unwrap(await api.POST("/api/v1/evidence/{file_id}/confirm", { params: { path: { file_id: presigned.file_id } } }));
      update(key, { file: out, progress: 100 });
    } catch (e) {
      const issues = Object.values(fieldErrors(e));
      update(key, { error: issues[0] ?? errorText(e, "The file could not be uploaded") });
    }
  };

  const choose = (list: FileList | null) => {
    const chosen = Array.from(list ?? []);
    const found: string[] = [];
    const room = maxFiles - uploads.length;
    if (chosen.length > room) found.push(batchMessage);
    const accepted = chosen.slice(0, Math.max(room, 0)).filter((f) => {
      const problem = fileProblem(f);
      if (problem) found.push(problem);
      return !problem;
    });
    setProblems(found);
    const added = accepted.map((f) => ({ key: `${f.name}-${f.size}-${Math.random()}`, name: f.name, size: f.size, progress: 0 }));
    onChange((current) => [...current, ...added]);
    accepted.forEach((f, i) => void upload(f, added[i].key));
    if (input.current) input.current.value = "";
  };

  return (
    <div className="space-y-2">
      <label className="inline-flex min-h-11 cursor-pointer items-center text-sm font-semibold text-primary">
        {label}
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          className="sr-only"
          disabled={disabled || uploads.length >= maxFiles}
          onChange={(e) => choose(e.target.files)}
        />
      </label>
      {hint && <p className="text-xs text-body">{hint}</p>}
      {uploads.length > 0 && (
        <ul aria-label="Attached files" className="space-y-1 text-sm">
          {uploads.map((u) => (
            <li key={u.key} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2">
              <span className="min-w-0">
                <span className="block truncate font-semibold text-navy">{u.file?.display_filename ?? u.name}</span>
                <span className="block text-xs text-body">{statusText(u, true)}</span>
              </span>
              <button
                type="button"
                className="min-h-11 text-xs font-semibold text-primary"
                onClick={() => onChange((c) => c.filter((x) => x.key !== u.key))}
                aria-label={`Remove ${u.name}`}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <div role="status" className="sr-only">
        {uploads.map((u) => (
          <span key={u.key}>{`${u.name}: ${statusText(u, false)}`}</span>
        ))}
      </div>
      {problems.length > 0 && (
        <ul role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
