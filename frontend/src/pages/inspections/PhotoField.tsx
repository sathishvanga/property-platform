import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { errorText, fieldErrors, unwrap } from "@/api/errors";
import { formatDateTime } from "@/lib/format";
import { EvidenceUploader, type Upload } from "../cases/EvidenceUploader";
import { Thumbnail } from "../cases/FileGallery";
import type { FileOut } from "./draft";

const PER_BATCH = 10;

/** "Taken 14 Jan 2027, 10:30 (device time, not verified)" and "Added 14 Jan 2027, 10:32". */
export function photoDates(f: FileOut): string[] {
  return [f.captured_at ? `Taken ${formatDateTime(f.captured_at)} (device time, not verified)` : null, `Added ${formatDateTime(f.created_at)}`].filter(
    (x): x is string => x !== null,
  );
}

/** Photos of a room, an observation or a meter: each upload is confirmed, linked to the
 * inspection, then referred to by id in the draft. A file still uploading, failed or refused
 * stays in the list and blocks saving until it is removed. `onAdd` must apply the photo to the
 * latest draft (by id), since it runs when the link finishes, after other edits may have been made. */
export function PhotoField({
  inspectionId,
  label,
  ids,
  files,
  max,
  onAdd,
  onRemove,
  onBlocking,
}: {
  inspectionId: string;
  label: string;
  ids: string[];
  files: Record<string, FileOut>;
  max: number;
  onAdd: (file: FileOut) => void;
  onRemove: (id: string) => void;
  onBlocking: (blocked: boolean) => void;
}) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const linking = useRef(new Set<string>());
  const blocked = uploads.length > 0;
  const report = useRef(onBlocking);
  useEffect(() => {
    report.current = onBlocking;
  }, [onBlocking]);
  useEffect(() => report.current(blocked), [blocked]);
  // A field removed with a photo still uploading or failed must not keep blocking the draft.
  useEffect(() => () => report.current(false), []);
  useEffect(() => {
    for (const u of uploads) {
      if (!u.file || u.error || linking.current.has(u.key)) continue;
      if (u.file.scan_status !== "clean" && u.file.scan_status !== "pending") continue;
      linking.current.add(u.key);
      const file = u.file;
      void (async () => {
        try {
          const linked = unwrap(
            await api.POST("/api/v1/inspections/{inspection_id}/files", {
              params: { path: { inspection_id: inspectionId } },
              body: { file_ids: [file.id] },
            }),
          );
          onAdd(linked[0] ?? file);
          setUploads((current) => current.filter((x) => x.key !== u.key));
        } catch (e) {
          const issues = Object.values(fieldErrors(e));
          setUploads((current) => current.map((x) => (x.key === u.key ? { ...x, error: issues[0] ?? errorText(e, "The photo could not be added") } : x)));
        }
      })();
    }
  }, [uploads, inspectionId, onAdd]);
  const room = Math.max(max - ids.length, 0);
  return (
    <div className="space-y-2">
      {ids.length > 0 && (
        <ul aria-label={label} className="space-y-1">
          {ids.map((id) => {
            const f = files[id];
            return (
              <li key={id} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2 text-sm">
                <span className="flex min-w-0 items-center gap-3">
                  {f?.has_thumbnail && <Thumbnail file={f} />}
                  <span className="min-w-0">
                    <span className="block font-semibold text-navy [overflow-wrap:anywhere]">{f?.display_filename || "Photo"}</span>
                    {f && photoDates(f).map((line) => <span key={line} className="block text-xs text-body">{line}</span>)}
                  </span>
                </span>
                <button type="button" className="min-h-11 text-xs font-semibold text-primary" onClick={() => onRemove(id)} aria-label={`Remove ${f?.display_filename || "photo"}`}>
                  Remove
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {room > 0 && (
        <EvidenceUploader
          label="Add photos"
          uploads={uploads}
          onChange={setUploads}
          maxFiles={Math.min(PER_BATCH, room)}
          batchMessage={room < PER_BATCH ? `You can add ${room} more here` : "You can add up to 10 files at a time"}
          presign={async (file) =>
            unwrap(
              await api.POST("/api/v1/inspections/{inspection_id}/files/presign", {
                params: { path: { inspection_id: inspectionId } },
                body: { filename: file.name, size_bytes: file.size },
              }),
            )
          }
        />
      )}
    </div>
  );
}
