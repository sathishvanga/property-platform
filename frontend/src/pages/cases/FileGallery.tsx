import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { externalRedirect } from "@/auth/externalRedirect";
import { sizeText } from "@/pages/messages/labels";
import { Button, useToast } from "@/ui";

type FileOut = components["schemas"]["FileOut"];

/** What people see instead of a download while a file is not clean (spec 8a, section 11). */
export function fileState(f: FileOut): string | null {
  if (f.display_filename === "") return "File removed under the retention policy";
  if (f.scan_status === "pending") return "Checking file";
  if (f.scan_status !== "clean") return "This file could not be accepted";
  return null;
}

export function Thumbnail({ file }: { file: FileOut }) {
  const link = useQuery({
    queryKey: ["evidence-thumbnail", file.id],
    staleTime: 4 * 60 * 1000,
    queryFn: async () => unwrap(await api.GET("/api/v1/evidence/{file_id}/thumbnail", { params: { path: { file_id: file.id } } })),
  });
  if (!link.data) return <span className="block h-20 w-20 rounded-lg bg-surface" aria-hidden />;
  return <img src={link.data.url} alt="" className="h-20 w-20 rounded-lg object-cover" />;
}

function FileItem({ file }: { file: FileOut }) {
  const toast = useToast();
  const state = fileState(file);
  const download = useMutation({
    mutationFn: async () => unwrap(await api.GET("/api/v1/evidence/{file_id}/download", { params: { path: { file_id: file.id } } })),
    onSuccess: (out) => externalRedirect.go(out.url),
    onError: (e) => toast.show(errorText(e, "Could not download the file"), "error"),
  });
  const picture = state === null && file.has_thumbnail;
  return (
    <li className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2 text-sm">
      <span className="flex min-w-0 items-center gap-3">
        {picture && <Thumbnail file={file} />}
        <span className="min-w-0">
          <span className="block font-semibold text-navy [overflow-wrap:anywhere]">{file.display_filename || "Removed file"}</span>
          <span className="block text-xs text-body">{state ?? sizeText(file.size_bytes)}</span>
        </span>
      </span>
      {state === null && (
        <Button variant="ghost" loading={download.isPending} onClick={() => download.mutate()} aria-label={`Download ${file.display_filename}`}>
          Download
        </Button>
      )}
    </li>
  );
}

/** Photos and files of an issue, a complaint or one of their updates: photos as thumbnails,
 * PDFs as file rows, each with "Download" once it is clean. */
export function FileGallery({ files, label = "Files" }: { files: FileOut[]; label?: string }) {
  if (files.length === 0) return null;
  return (
    <ul aria-label={label} className="space-y-1">
      {files.map((f) => (
        <FileItem key={f.id} file={f} />
      ))}
    </ul>
  );
}
