import type { components } from "@/api/schema";

type PresignedPostOut = components["schemas"]["PresignedPostOut"];

export class UploadError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UploadError";
  }
}

export const s3Upload = {
  /** `sendContentType: false` for policies without a Content-Type condition (agreement documents,
   * whose real format the API sniffs): S3 refuses form fields the policy does not name. */
  post(upload: PresignedPostOut, file: File, onProgress: (percent: number) => void, { sendContentType = true } = {}): Promise<void> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      for (const [name, value] of Object.entries(upload.fields)) form.append(name, value);
      if (sendContentType && !Object.keys(upload.fields).some((k) => k.toLowerCase() === "content-type")) form.append("Content-Type", file.type);
      form.append("file", file); // S3 ignores every field after the file, so it goes last
      const xhr = new XMLHttpRequest();
      xhr.open("POST", upload.url);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && e.total > 0) onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress(100);
          resolve();
        } else {
          reject(new UploadError(`upload failed with status ${xhr.status}`));
        }
      };
      xhr.onerror = () => reject(new UploadError("upload failed"));
      xhr.onabort = () => reject(new UploadError("upload aborted"));
      xhr.ontimeout = () => reject(new UploadError("upload timed out"));
      xhr.send(form);
    });
  },
};
