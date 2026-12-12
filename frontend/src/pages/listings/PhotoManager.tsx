import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { ApiError, errorText, unwrap } from "@/api/errors";
import { Icon } from "@/layout/Icon";
import { Button, Card, Dialog, StatusBadge, useToast } from "@/ui";
import { s3Upload, UploadError } from "./upload";

type ListingOut = components["schemas"]["ListingOut"];
type PhotoOut = components["schemas"]["PhotoOut"];
type Upload = { id: string; name: string; progress: number; error: string | null; done: boolean };

export const MAX_PHOTOS = 20;
export const MAX_BYTES = 10485760;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

export function PhotoManager({ listing }: { listing: ListingOut }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [toDelete, setToDelete] = useState<PhotoOut | null>(null);
  const readOnly = listing.status === "closed";
  const photos = [...listing.photos].sort((a, b) => a.position - b.position);
  const live = photos.filter((p) => p.status !== "rejected");
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["listings"] });
  const updateFrom = (updated: ListingOut) => {
    queryClient.setQueryData(["listings", { property_id: updated.property_id }], updated.status === "closed" ? null : updated);
    return refresh();
  };
  const patch = (id: string, change: Partial<Upload>) =>
    setUploads((prev) => prev.map((u) => (u.id === id ? { ...u, ...change } : u)));

  async function uploadOne(file: File, id: string) {
    try {
      const start = unwrap(
        await api.POST("/api/v1/listings/{listing_id}/photos", { params: { path: { listing_id: listing.id } } }),
      );
      await s3Upload.post(start.upload, file, (progress) => patch(id, { progress }));
      unwrap(
        await api.POST("/api/v1/listings/{listing_id}/photos/{photo_id}/complete", {
          params: { path: { listing_id: listing.id, photo_id: start.photo_id } },
        }),
      );
      patch(id, { progress: 100, done: true });
    } catch (e) {
      const message =
        e instanceof ApiError && e.problem.status === 422
          ? "This file isn't a valid JPEG, PNG or WebP image."
          : e instanceof UploadError
            ? "The upload failed. Please try again."
            : errorText(e, "The upload failed. Please try again.");
      patch(id, { error: message });
    }
  }

  async function onFiles(list: FileList | null) {
    const files = Array.from(list ?? []);
    if (inputRef.current) inputRef.current.value = "";
    const room = MAX_PHOTOS - live.length;
    const queued: Upload[] = [];
    const work: [File, string][] = [];
    files.forEach((file, i) => {
      const id = `${Date.now()}-${i}`;
      let error: string | null = null;
      if (!TYPES.includes(file.type)) error = "Only JPEG, PNG or WebP images can be uploaded.";
      else if (file.size > MAX_BYTES) error = "This file is larger than 10 MB.";
      else if (work.length >= room) error = `A listing can have at most ${MAX_PHOTOS} photos.`;
      queued.push({ id, name: file.name, progress: 0, error, done: false });
      if (!error) work.push([file, id]);
    });
    setUploads(queued);
    for (const [file, id] of work) await uploadOne(file, id);
    if (work.length > 0) await refresh();
  }

  const reorder = useMutation({
    mutationFn: async (photoIds: string[]) =>
      unwrap(
        await api.PUT("/api/v1/listings/{listing_id}/photos/order", {
          params: { path: { listing_id: listing.id } },
          body: { photo_ids: photoIds },
        }),
      ),
    onSuccess: (updated) => updateFrom(updated),
    onError: (e) => toast.show(errorText(e, "Could not reorder the photos"), "error"),
  });

  const remove = useMutation({
    mutationFn: async (photoId: string) =>
      unwrap(
        await api.DELETE("/api/v1/listings/{listing_id}/photos/{photo_id}", {
          params: { path: { listing_id: listing.id, photo_id: photoId } },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Photo deleted");
    },
    onError: (e) => toast.show(errorText(e, "Could not delete the photo"), "error"),
    onSettled: () => setToDelete(null),
  });

  const move = (index: number, delta: -1 | 1) => {
    const ids = live.map((p) => p.id);
    const [moved] = ids.splice(index, 1);
    ids.splice(index + delta, 0, moved);
    reorder.mutate(ids);
  };

  const full = live.length >= MAX_PHOTOS;

  return (
    <Card title="Photos">
      <p className="text-sm text-body">
        {live.length} of {MAX_PHOTOS}. The first photo is the main one. JPEG, PNG or WebP, up to 10 MB each. Location data is removed from every photo.
      </p>
      {photos.length === 0 ? (
        <p className="mt-3 text-sm font-semibold text-navy">No photos yet. Add at least one before publishing.</p>
      ) : (
        <ol className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
          {photos.map((p, i) => (
            <li key={p.id} className="rounded-xl border border-line p-2">
              {p.thumb_url ? (
                <img src={p.thumb_url} alt={`Photo ${i + 1}`} className="aspect-[4/3] w-full rounded-lg object-cover" />
              ) : (
                <div className="flex aspect-[4/3] items-center justify-center rounded-lg bg-surface text-body" role="img" aria-label={`Photo ${i + 1}`}>
                  <Icon name="photo" />
                </div>
              )}
              <div className="mt-2 flex items-center justify-between gap-1">
                <StatusBadge status={p.status} />
                {live[0]?.id === p.id && <span className="text-xs font-semibold text-navy">Main photo</span>}
              </div>
              {p.status === "rejected" && (
                <p className="mt-2 text-xs font-semibold text-red-700">This photo was rejected. Delete it and upload a valid image.</p>
              )}
              {!readOnly && (
                <div className="mt-2 flex gap-1">
                  {p.status !== "rejected" && (
                    <>
                      <Button variant="secondary" className="w-11 px-0" aria-label={`Move photo ${i + 1} earlier`} disabled={live[0]?.id === p.id || reorder.isPending} onClick={() => move(live.indexOf(p), -1)}>
                        <Icon name="chevronLeft" />
                      </Button>
                      <Button variant="secondary" className="w-11 px-0" aria-label={`Move photo ${i + 1} later`} disabled={live[live.length - 1]?.id === p.id || reorder.isPending} onClick={() => move(live.indexOf(p), 1)}>
                        <Icon name="chevronRight" />
                      </Button>
                    </>
                  )}
                  <Button variant="destructive" className="flex-1 px-2" aria-label={`Delete photo ${i + 1}`} onClick={() => setToDelete(p)}>
                    Delete
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
      {!readOnly && (
      <div className="mt-4">
        <input
          id={inputId}
          ref={inputRef}
          type="file"
          accept={TYPES.join(",")}
          multiple
          disabled={full}
          className="peer sr-only"
          onChange={(e) => void onFiles(e.target.files)}
        />
        <label
          htmlFor={inputId}
          className={`inline-flex h-11 w-full cursor-pointer items-center justify-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark peer-focus-visible:ring-2 peer-focus-visible:ring-primary/40 peer-focus-visible:ring-offset-2 md:w-auto ${full ? "pointer-events-none opacity-60" : ""}`}
        >
          Add photos
        </label>
        {full && <p className="mt-1 text-xs text-body">This listing has the maximum of {MAX_PHOTOS} photos.</p>}
      </div>
      )}
      {uploads.length > 0 && (
        <ul aria-label="Uploads" aria-live="polite" className="mt-3 space-y-2">
          {uploads.map((u) => (
            <li key={u.id} className="text-sm">
              <div className="flex justify-between gap-2">
                <span className="truncate text-navy">{u.name}</span>
                <span className="shrink-0 text-body">{u.error ? "Failed" : u.done ? "Uploaded" : `${u.progress}%`}</span>
              </div>
              {!u.error && !u.done && (
                <progress className="h-2 w-full" max={100} value={u.progress} aria-label={`Uploading ${u.name}`} />
              )}
              {u.error && <p role="alert" className="text-xs font-semibold text-red-700">{u.name}: {u.error}</p>}
            </li>
          ))}
        </ul>
      )}
      <Dialog
        open={toDelete !== null}
        title="Delete this photo?"
        onClose={() => setToDelete(null)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setToDelete(null)}>Cancel</Button>
            <Button variant="destructive" loading={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete.id)}>Delete photo</Button>
          </>
        }
      >
        The photo is removed from the listing, including the public copy if the listing is published.
      </Dialog>
    </Card>
  );
}
