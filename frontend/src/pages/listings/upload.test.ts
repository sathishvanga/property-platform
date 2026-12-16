import { s3Upload, UploadError } from "./upload";

class FakeXhr {
  static last: FakeXhr | null = null;
  method = "";
  url = "";
  body: FormData | null = null;
  status = 0;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  ontimeout: (() => void) | null = null;
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  send(body: FormData) {
    this.body = body;
    FakeXhr.last = this;
  }
}

beforeEach(() => vi.stubGlobal("XMLHttpRequest", FakeXhr));
afterEach(() => vi.unstubAllGlobals());

const file = new File(["abc"], "kitchen.jpg", { type: "image/jpeg" });

test("posts the presigned fields, the content type and then the file", async () => {
  const progress: number[] = [];
  const done = s3Upload.post({ url: "https://bucket.test/", fields: { key: "uploads/a/ph-3", policy: "p", "x-amz-signature": "s" } }, file, (p) => progress.push(p));
  const xhr = FakeXhr.last!;
  expect(xhr.method).toBe("POST");
  expect(xhr.url).toBe("https://bucket.test/");
  expect([...xhr.body!.keys()]).toEqual(["key", "policy", "x-amz-signature", "Content-Type", "file"]);
  expect(xhr.body!.get("Content-Type")).toBe("image/jpeg");
  xhr.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 200 });
  xhr.status = 204;
  xhr.onload?.();
  await done;
  expect(progress).toEqual([25, 100]);
});

test("does not add Content-Type when the presigned fields already have it", async () => {
  const done = s3Upload.post({ url: "https://bucket.test/", fields: { key: "k", "Content-Type": "image/jpeg" } }, file, () => {});
  const xhr = FakeXhr.last!;
  expect([...xhr.body!.keys()]).toEqual(["key", "Content-Type", "file"]);
  xhr.status = 204;
  xhr.onload?.();
  await done;
});

test("rejects on an error status or a network error", async () => {
  const denied = s3Upload.post({ url: "https://bucket.test/", fields: {} }, file, () => {});
  FakeXhr.last!.status = 403;
  FakeXhr.last!.onload?.();
  await expect(denied).rejects.toBeInstanceOf(UploadError);
  const offline = s3Upload.post({ url: "https://bucket.test/", fields: {} }, file, () => {});
  FakeXhr.last!.onerror?.();
  await expect(offline).rejects.toBeInstanceOf(UploadError);
});

test("rejects on abort and timeout, and honours a lower-case content-type field", async () => {
  const aborted = s3Upload.post({ url: "https://bucket.test/", fields: { "content-type": "image/jpeg" } }, file, () => {});
  expect([...FakeXhr.last!.body!.keys()]).toEqual(["content-type", "file"]);
  FakeXhr.last!.onabort?.();
  await expect(aborted).rejects.toBeInstanceOf(UploadError);
  const slow = s3Upload.post({ url: "https://bucket.test/", fields: {} }, file, () => {});
  FakeXhr.last!.ontimeout?.();
  await expect(slow).rejects.toBeInstanceOf(UploadError);
});

test("leaves the content type out when the policy does not name it", async () => {
  const done = s3Upload.post({ url: "https://bucket.test/", fields: { key: "incoming/a/b/u" } }, file, () => {}, { sendContentType: false });
  const xhr = FakeXhr.last!;
  expect([...xhr.body!.keys()]).toEqual(["key", "file"]);
  xhr.status = 204;
  xhr.onload?.();
  await done;
});
