import { ApiError } from "@/api/errors";

/** Saving a file through the browser. An object, so tests can replace `save`. */
export const download = {
  save(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  },
};

/** The file name a Content-Disposition header gives (the UTF-8 form first), or the fallback. */
export function filenameOf(response: Response, fallback: string): string {
  const header = response.headers.get("Content-Disposition") ?? "";
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      // a malformed name: try the plain one
    }
  }
  const plain = /filename="([^"]+)"/i.exec(header);
  return plain ? plain[1] : fallback;
}

/** The first validation message (exports refuse in the query), else the problem's text. */
export function problemMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.problem.errors?.[0]?.msg ?? error.message;
  return fallback;
}
