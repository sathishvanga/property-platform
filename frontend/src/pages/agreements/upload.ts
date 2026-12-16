import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { ApiError, unwrap } from "@/api/errors";
import { s3Upload, UploadError } from "../listings/upload";

type ConfirmIn = components["schemas"]["ConfirmIn"];
type AgreementOut = components["schemas"]["AgreementOut"];
export type FileKind = ConfirmIn["kind"];

export const MAX_BYTES = 20 * 1024 * 1024;
export const ACCEPT: Record<FileKind, string> = {
  unsigned: ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  executed: ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  signed: ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png",
};
const EXTENSIONS: Record<FileKind, string[]> = {
  unsigned: ["pdf", "docx"],
  executed: ["pdf", "docx"],
  signed: ["pdf", "jpg", "jpeg", "png"],
};

/** Quick checks before uploading (the API checks the real format again). */
export function fileError(file: File | null, kind: FileKind): string | null {
  if (!file) return "Choose a file";
  const ext = file.name.toLowerCase().split(".").pop() ?? "";
  if (!EXTENSIONS[kind].includes(ext)) {
    return kind === "signed" ? "Upload the signed copy as a PDF, JPEG or PNG file" : "Upload the agreement as a PDF or Word (DOCX) file";
  }
  if (file.size === 0 || file.size > MAX_BYTES) return "The file must be 20 MB or smaller";
  return null;
}

/** Presign, send the bytes straight to storage, then confirm with the details. */
export async function uploadAgreementFile(
  agreementId: string,
  file: File,
  details: Omit<ConfirmIn, "upload_id" | "filename" | "responsibility_confirmed"> & { responsibility_confirmed?: boolean },
  onProgress: (percent: number) => void,
): Promise<AgreementOut> {
  const path = { agreement_id: agreementId };
  const start = unwrap(
    await api.POST("/api/v1/agreements/{agreement_id}/files/presign", {
      params: { path },
      body: { kind: details.kind, signer_id: details.signer_id ?? null },
    }),
  );
  try {
    await s3Upload.post(start.upload, file, onProgress, { sendContentType: false });
  } catch (e) {
    if (e instanceof UploadError) {
      throw new ApiError({ type: "upload-failed", title: "Upload failed", status: 0, detail: "The upload did not finish. Check your connection and try again." });
    }
    throw e;
  }
  return unwrap(
    await api.POST("/api/v1/agreements/{agreement_id}/files", {
      params: { path },
      body: { ...details, responsibility_confirmed: details.responsibility_confirmed ?? false, upload_id: start.upload_id, filename: file.name },
    }),
  );
}
