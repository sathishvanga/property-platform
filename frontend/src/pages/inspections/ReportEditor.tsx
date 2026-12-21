import { useMutation, useQuery } from "@tanstack/react-query";
import { useContext, useEffect, useMemo, useRef, useState } from "react";
import { UNSAFE_NavigationContext, useLocation, useNavigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, fieldErrors, unwrap } from "@/api/errors";
import { todayIso } from "@/lib/format";
import { Button, Card, CheckboxField, DateField, Dialog, FormError, LoadError, PageHeader, SelectField, Spinner, TextArea, TextField } from "@/ui";
import { options } from "../cases/labels";
import {
  LIMITS,
  METER_TYPES,
  emptyMeter,
  emptyObservation,
  emptyRoom,
  fromOut,
  publishProblems,
  saveProblems,
  toBody,
  type Draft,
  type DraftOut,
  type FileOut,
  type Meter,
  type Observation,
  type Room,
} from "./draft";
import { CONDITIONS, SEVERITIES, TENANT_PRESENT } from "./labels";
import { PhotoField } from "./PhotoField";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

const MOVES = new Set(["check_in", "check_out"]);
const labelsOf = (m: Record<string, [string, unknown]>) => Object.fromEntries(Object.entries(m).map(([k, [t]]) => [k, t]));

const TRAP = "reportEditorGuard";
const onTrap = () => (window.history.state as Record<string, unknown> | null)?.[TRAP] === true;

/** Asks "Leave without saving?" before the person leaves unsaved changes (spec 8b, section 11).
 * The app uses BrowserRouter, so there is no `useBlocker`. Instead:
 * - links and `navigate()` anywhere in the app go through the router's navigator, which is wrapped
 *   while the editor is open;
 * - browser back and swipe are caught by a copy of the current history entry pushed while there
 *   are unsaved changes: going back lands on the same page, where the question is asked, and
 *   going forward again onto that copy counts as "Stay";
 * - closing or reloading the tab gets the browser's own warning.
 * `free()` lets the next navigation through without asking (after publishing). */
function useLeaveGuard(unsaved: boolean): { leaving: boolean; stay: () => void; leave: () => void; free: () => void } {
  const { navigator } = useContext(UNSAFE_NavigationContext);
  const location = useLocation();
  const [pending, setPending] = useState<(() => void) | null>(null);
  const unsavedRef = useRef(unsaved);
  const freed = useRef(false);
  // Only when the router drives the address bar (not MemoryRouter).
  const here = `${location.pathname}${location.search}`;
  const browser = typeof window !== "undefined" && `${window.location.pathname}${window.location.search}` === here;
  const hereRef = useRef(here);
  useEffect(() => {
    unsavedRef.current = unsaved;
    hereRef.current = here;
  }, [unsaved, here]);
  const arm = () => {
    if (browser && !onTrap()) window.history.pushState({ ...((window.history.state as object | null) ?? {}), [TRAP]: true }, "", window.location.href);
  };
  useEffect(() => {
    if (unsaved) arm();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unsaved, browser]);
  useEffect(() => {
    type Nav = { push: (...a: unknown[]) => void; replace: (...a: unknown[]) => void; go: (delta: number) => void };
    const nav = navigator as unknown as Nav;
    const { push, replace, go } = nav;
    const ask = (move: () => void) => {
      if (freed.current || !unsavedRef.current) move();
      else setPending(() => move);
    };
    // Leaving from the guard entry replaces it, so it does not stay in the history.
    nav.push = (...a) => ask(() => (onTrap() ? replace : push)(...a));
    nav.replace = (...a) => ask(() => replace(...a));
    nav.go = (delta) => ask(() => go(onTrap() && delta < 0 ? delta - 1 : delta));
    const onPop = () => {
      if (freed.current) return;
      if (onTrap()) {
        // Forward again onto the guard entry while the question is open: the person stayed.
        setPending(null);
        return;
      }
      // Back from the guard entry lands on this same page; a jump further back cannot be stopped.
      if (`${window.location.pathname}${window.location.search}` !== hereRef.current) return;
      // Leave from wherever the person is by then (on the guard entry, it is two steps back).
      const back = () => window.history.go(onTrap() ? -2 : -1);
      if (!unsavedRef.current) {
        freed.current = true;
        back();
      } else setPending(() => back);
    };
    const onUnload = (e: BeforeUnloadEvent) => {
      if (!freed.current && unsavedRef.current) e.preventDefault();
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("beforeunload", onUnload);
    return () => {
      nav.push = push;
      nav.replace = replace;
      nav.go = go;
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("beforeunload", onUnload);
    };
  }, [navigator]);
  return {
    leaving: pending !== null,
    stay: () => {
      setPending(null);
      if (unsavedRef.current) arm();
    },
    leave: () => {
      const move = pending;
      setPending(null);
      freed.current = true;
      move?.();
    },
    free: () => {
      freed.current = true;
    },
  };
}

type Editors = {
  inspectionId: string;
  files: Record<string, FileOut>;
  addFile: (f: FileOut) => void;
  blockers: (key: string) => (blocked: boolean) => void;
};

/** Changes go through `update`, applied to the latest draft by id, so a photo link finishing later
 * cannot undo other edits. */
function ObservationEditor({ value, update, onRemove, editors }: { value: Observation; update: (change: (o: Observation) => Observation) => void; onRemove: () => void; editors: Editors }) {
  return (
    <li className="space-y-2 rounded-xl border border-line p-3">
      <TextArea label="What did you see?" name={`observation-${value.id}`} value={value.text} onChange={(text) => update((o) => ({ ...o, text }))} maxLength={LIMITS.observation} rows={2} required />
      <SelectField label="Severity" name={`severity-${value.id}`} value={value.severity} onChange={(v) => update((o) => ({ ...o, severity: v as Observation["severity"] }))} options={options(labelsOf(SEVERITIES))} />
      <CheckboxField label="Needs follow-up" name={`follow-up-${value.id}`} checked={value.follow_up} onChange={(follow_up) => update((o) => ({ ...o, follow_up }))} />
      <PhotoField
        inspectionId={editors.inspectionId}
        label="Observation photos"
        ids={value.photo_ids}
        files={editors.files}
        max={LIMITS.observationPhotos}
        onAdd={(f) => {
          editors.addFile(f);
          update((o) => ({ ...o, photo_ids: [...o.photo_ids, f.id] }));
        }}
        onRemove={(id) => update((o) => ({ ...o, photo_ids: o.photo_ids.filter((x) => x !== id) }))}
        onBlocking={editors.blockers(`o-${value.id}`)}
      />
      <Button variant="ghost" onClick={onRemove}>
        Remove observation
      </Button>
    </li>
  );
}

function RoomEditor({
  room,
  index,
  count,
  update,
  onMove,
  onRemove,
  editors,
}: {
  room: Room;
  index: number;
  count: number;
  update: (change: (r: Room) => Room) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
  editors: Editors;
}) {
  const title = room.name.trim() || `Room ${index + 1}`;
  const updateObservation = (id: string, change: (o: Observation) => Observation) =>
    update((r) => ({ ...r, observations: r.observations.map((x) => (x.id === id ? change(x) : x)) }));
  return (
    <details open className="rounded-card border border-line bg-white p-4">
      <summary className="min-h-11 cursor-pointer text-sm font-semibold text-navy">{title}</summary>
      <div className="mt-3 space-y-3">
        <TextField label="Room name" name={`room-name-${room.id}`} value={room.name} onChange={(name) => update((r) => ({ ...r, name }))} maxLength={LIMITS.roomName} required />
        <SelectField
          label="Condition"
          name={`condition-${room.id}`}
          value={room.condition ?? ""}
          onChange={(v) => update((r) => ({ ...r, condition: (v || null) as Room["condition"] }))}
          options={[{ value: "", label: "Choose a condition" }, ...options(labelsOf(CONDITIONS))]}
        />
        <TextArea label="Notes" name={`notes-${room.id}`} value={room.notes} onChange={(notes) => update((r) => ({ ...r, notes }))} maxLength={LIMITS.text} rows={3} />
        <TextArea label="Inventory changes" name={`inventory-${room.id}`} value={room.inventory_changes} onChange={(v) => update((r) => ({ ...r, inventory_changes: v }))} maxLength={LIMITS.text} rows={2} />
        <div>
          <p className="text-sm font-semibold text-navy">Photos</p>
          <PhotoField
            inspectionId={editors.inspectionId}
            label={`${title} photos`}
            ids={room.photo_ids}
            files={editors.files}
            max={LIMITS.roomPhotos}
            onAdd={(f) => {
              editors.addFile(f);
              update((r) => ({ ...r, photo_ids: [...r.photo_ids, f.id] }));
            }}
            onRemove={(id) => update((r) => ({ ...r, photo_ids: r.photo_ids.filter((x) => x !== id) }))}
            onBlocking={editors.blockers(`r-${room.id}`)}
          />
        </div>
        <div>
          <p className="text-sm font-semibold text-navy">Observations</p>
          <ul aria-label={`${title} observations`} className="mt-2 space-y-2">
            {room.observations.map((o) => (
              <ObservationEditor
                key={o.id}
                value={o}
                update={(change) => updateObservation(o.id, change)}
                onRemove={() => update((r) => ({ ...r, observations: r.observations.filter((x) => x.id !== o.id) }))}
                editors={editors}
              />
            ))}
          </ul>
          <Button
            variant="secondary"
            className="mt-2"
            disabled={room.observations.length >= LIMITS.observations}
            onClick={() => update((r) => (r.observations.length >= LIMITS.observations ? r : { ...r, observations: [...r.observations, emptyObservation()] }))}
          >
            Add observation
          </Button>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" disabled={index === 0} onClick={() => onMove(-1)} aria-label={`Move ${title} up`}>
            Move up
          </Button>
          <Button variant="ghost" disabled={index === count - 1} onClick={() => onMove(1)} aria-label={`Move ${title} down`}>
            Move down
          </Button>
          <Button variant="ghost" onClick={onRemove} aria-label={`Remove ${title}`}>
            Remove room
          </Button>
        </div>
      </div>
    </details>
  );
}

function MeterEditor({ meter, index, update, onRemove, editors }: { meter: Meter; index: number; update: (change: (m: Meter) => Meter) => void; onRemove: () => void; editors: Editors }) {
  return (
    <li className="space-y-2 rounded-xl border border-line p-3">
      <p className="text-sm font-semibold text-navy">{`Meter ${index + 1}`}</p>
      <SelectField label="Type" name={`meter-type-${meter.id}`} value={meter.type} onChange={(v) => update((m) => ({ ...m, type: v as Meter["type"] }))} options={options(METER_TYPES)} />
      <div className="grid gap-3 md:grid-cols-2">
        <TextField label="Label" name={`meter-label-${meter.id}`} value={meter.label} onChange={(label) => update((m) => ({ ...m, label }))} maxLength={80} />
        <TextField label="Serial number" name={`meter-serial-${meter.id}`} value={meter.serial} onChange={(serial) => update((m) => ({ ...m, serial }))} maxLength={40} />
        <TextField label="Reading" name={`meter-reading-${meter.id}`} value={meter.reading} onChange={(reading) => update((m) => ({ ...m, reading }))} maxLength={20} inputMode="decimal" />
        <TextField label="Unit" name={`meter-unit-${meter.id}`} value={meter.unit} onChange={(unit) => update((m) => ({ ...m, unit }))} maxLength={10} />
      </div>
      <PhotoField
        inspectionId={editors.inspectionId}
        label={`Meter ${index + 1} photo`}
        ids={meter.photo_id ? [meter.photo_id] : []}
        files={editors.files}
        max={1}
        onAdd={(f) => {
          editors.addFile(f);
          update((m) => ({ ...m, photo_id: f.id }));
        }}
        onRemove={() => update((m) => ({ ...m, photo_id: null }))}
        onBlocking={editors.blockers(`m-${meter.id}`)}
      />
      <Button variant="ghost" onClick={onRemove}>
        Remove meter
      </Button>
    </li>
  );
}

function PublishDialog({
  inspection,
  version,
  saving,
  error,
  onPublish,
  onClose,
}: {
  inspection: Inspection;
  version: number;
  saving: boolean;
  error: unknown;
  onPublish: (body: { change_note: string; share_with_tenants: boolean }) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const [share, setShare] = useState(MOVES.has(inspection.purpose));
  const [problem, setProblem] = useState<string | undefined>();
  // The version shown can be out of date (someone else published meanwhile): when the server asks
  // what changed, show the field so the person is not stuck.
  const serverNote = fieldErrors(error).change_note;
  const unknownVersion = version < 2 && serverNote !== undefined;
  const needsNote = version >= 2 || unknownVersion;
  const name = unknownVersion ? "new version" : `version ${version}`;
  return (
    <Dialog open title={unknownVersion ? "Publish a new version?" : `Publish ${name}?`} onClose={onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (needsNote && note.trim() === "") setProblem("Say what changed in this version");
          else if (note.trim().length > 1000) setProblem("Enter up to 1,000 characters");
          else onPublish({ change_note: note, share_with_tenants: inspection.tenancy_id !== null && share });
        }}
      >
        {needsNote && (
          <TextArea label="What changed?" name="change_note" value={note} onChange={setNote} maxLength={1000} rows={3} required error={problem ?? serverNote} />
        )}
        {inspection.tenancy_id && <CheckboxField label="Share with the tenants" name="share_with_tenants" checked={share} onChange={setShare} />}
        <p role="note" className="text-xs text-body">Published versions cannot be changed. Corrections are published as a new version.</p>
        <FormError error={serverNote ? null : error} fallback="Could not publish the report" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            {`Publish ${name}`}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function firstMessage(error: unknown): string | null {
  const messages = Object.values(fieldErrors(error));
  return messages[0] ?? null;
}

/** The report editor (spec 8b, section 11): one draft per inspection, saved by revision. */
export function ReportEditor() {
  const { inspectionId = "" } = useParams();
  const inspection = useQuery({
    queryKey: inspectionKey(inspectionId),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: inspectionId } } })),
  });
  const draft = useQuery({
    queryKey: [...inspectionKey(inspectionId), "draft"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/draft", { params: { path: { inspection_id: inspectionId } } })),
    staleTime: Infinity,
    // Saves do not write to this cache, so a cached copy would bring back an old revision.
    gcTime: 0,
  });
  if (inspection.isPending || draft.isPending) return <Spinner />;
  if (inspection.error) return <LoadError error={inspection.error} thing="inspection" onRetry={() => void inspection.refetch()} />;
  if (draft.error) return <LoadError error={draft.error} thing="draft" onRetry={() => void draft.refetch()} />;
  return <Editor key={`${draft.dataUpdatedAt}`} inspection={inspection.data} out={draft.data} reload={() => void draft.refetch()} />;
}

function Editor({ inspection, out, reload }: { inspection: Inspection; out: DraftOut; reload: () => void }) {
  const navigate = useNavigate();
  const refresh = useRefreshInspections();
  const [value, setValue] = useState<Draft>(() => fromOut(out));
  const [saved, setSaved] = useState(() => JSON.stringify(fromOut(out)));
  const [files, setFiles] = useState<Record<string, FileOut>>(() => Object.fromEntries(out.files.map((f) => [f.id, f])));
  const [blocked, setBlocked] = useState<Record<string, boolean>>({});
  const [problems, setProblems] = useState<string[]>([]);
  const [publishing, setPublishing] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const [include, setInclude] = useState<"rooms" | "rooms_and_notes">("rooms");
  const [announcement, setAnnouncement] = useState("");
  const [nextVersion, setNextVersion] = useState(out.next_version);
  const [confirming, setConfirming] = useState<"start" | "reload" | null>(null);
  const dirty = JSON.stringify(value) !== saved;
  const anyBlocked = Object.values(blocked).some(Boolean);
  // Photos still uploading or linking are unsaved work too.
  const guard = useLeaveGuard(dirty || anyBlocked);
  const editors = useMemo<Editors>(
    () => ({
      inspectionId: inspection.id,
      files,
      addFile: (f) => setFiles((current) => ({ ...current, [f.id]: f })),
      blockers: (key) => (b) => setBlocked((current) => (current[key] === b ? current : { ...current, [key]: b })),
    }),
    [inspection.id, files],
  );
  const accept = (next: DraftOut) => {
    const d = fromOut(next);
    setValue(d);
    setSaved(JSON.stringify(d));
    setFiles((current) => ({ ...current, ...Object.fromEntries(next.files.map((f) => [f.id, f])) }));
    setNextVersion(next.next_version);
  };
  const save = useMutation({
    mutationFn: async (d: Draft) =>
      unwrap(await api.PUT("/api/v1/inspections/{inspection_id}/draft", { params: { path: { inspection_id: inspection.id } }, body: toBody(d) })),
    // Keep what was typed or added while the save was on its way: only the revision moves on, and
    // what was sent becomes the saved copy.
    onSuccess: (next, sent) => {
      setValue((v) => ({ ...v, revision: next.revision }));
      setSaved(JSON.stringify({ ...sent, revision: next.revision }));
      setFiles((current) => ({ ...current, ...Object.fromEntries(next.files.map((f) => [f.id, f])) }));
      setNextVersion(next.next_version);
      setAnnouncement("Draft saved");
    },
  });
  const start = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/draft/start-from-previous", {
          params: { path: { inspection_id: inspection.id } },
          body: { revision: value.revision, include },
        }),
      ),
    onSuccess: (next) => {
      accept(next);
      setAnnouncement("Rooms copied from the last report");
    },
  });
  const publish = useMutation({
    mutationFn: async (body: { change_note: string; share_with_tenants: boolean }) => {
      const current = dirty ? await save.mutateAsync(value) : null;
      const revision = current ? current.revision : value.revision;
      return unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/reports", {
          params: { path: { inspection_id: inspection.id } },
          body: { revision, ...body },
        }),
      );
    },
    onSuccess: async () => {
      setPublishing(false);
      await refresh(inspection.id);
      guard.free();
      navigate(`/inspections/${inspection.id}`);
    },
  });
  const conflict = [save.error, start.error, publish.error].find((e) => e instanceof ApiError && e.problem.status === 409) as ApiError | undefined;
  const updateRoom = (id: string, change: (r: Room) => Room) => setValue((v) => ({ ...v, rooms: v.rooms.map((x) => (x.id === id ? change(x) : x)) }));
  const moveRoom = (id: string, by: number) =>
    setValue((v) => {
      const i = v.rooms.findIndex((r) => r.id === id);
      if (i < 0 || i + by < 0 || i + by >= v.rooms.length) return v;
      const rooms = [...v.rooms];
      const [room] = rooms.splice(i, 1);
      rooms.splice(i + by, 0, room);
      return { ...v, rooms };
    });
  const updateMeter = (id: string, change: (m: Meter) => Meter) => setValue((v) => ({ ...v, meters: v.meters.map((x) => (x.id === id ? change(x) : x)) }));
  const onStart = () => (dirty ? setConfirming("start") : start.mutate());
  // Photos still uploading are lost on reload too.
  const onReload = () => (dirty || anyBlocked ? setConfirming("reload") : reload());
  const onSave = () => {
    const found = saveProblems(value);
    setProblems(found);
    if (found.length === 0) save.mutate(value);
  };
  const onPublish = () => {
    const found = publishProblems(value, todayIso());
    setProblems(found);
    if (found.length === 0) setPublishing(true);
  };
  const roomToRemove = value.rooms.find((r) => r.id === removing);
  return (
    <div className="space-y-4">
      <PageHeader title={`Inspection report: ${inspection.reference}`} back={`/inspections/${inspection.id}`} />
      {conflict ? (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{conflict.message}</span>
          <Button variant="secondary" onClick={onReload}>
            Reload
          </Button>
        </div>
      ) : null}
      {out.can_start_from_previous && (
        <Card title="Start from the last report">
          <div className="flex flex-wrap items-end gap-3">
            <SelectField
              label="What to copy"
              name="include"
              value={include}
              onChange={(v) => setInclude(v as "rooms" | "rooms_and_notes")}
              options={[
                { value: "rooms", label: "Room names only" },
                { value: "rooms_and_notes", label: "Room names, conditions and notes" },
              ]}
            />
            <Button variant="secondary" loading={start.isPending} disabled={anyBlocked || save.isPending} onClick={onStart}>
              Start from the last report
            </Button>
          </div>
          <p className="mt-2 text-xs text-body">This replaces the rooms in the draft. Photos and observations are not copied.</p>
          <FormError error={start.error && !conflict ? start.error : null} fallback="Could not copy the last report" />
        </Card>
      )}
      {/* Copying in the last report replaces the draft: edits made meanwhile would be lost. */}
      <fieldset disabled={start.isPending} aria-busy={start.isPending || undefined} className="min-w-0 space-y-4">
        <Card>
          <div className="space-y-3">
            <DateField label="Date carried out" name="conducted_on" value={value.conducted_on} max={todayIso()} onChange={(conducted_on) => setValue((v) => ({ ...v, conducted_on }))} />
            <TextField label="Who attended" name="attendees" value={value.attendees} onChange={(attendees) => setValue((v) => ({ ...v, attendees }))} maxLength={LIMITS.attendees} />
            <SelectField
              label="Was a tenant present?"
              name="tenant_present"
              value={value.tenant_present}
              onChange={(t) => setValue((v) => ({ ...v, tenant_present: t as Draft["tenant_present"] }))}
              options={options(TENANT_PRESENT)}
            />
            <TextArea label="Summary" name="summary" value={value.summary} onChange={(summary) => setValue((v) => ({ ...v, summary }))} maxLength={LIMITS.summary} rows={4} />
          </div>
        </Card>
        <section aria-label="Rooms" className="space-y-3">
          {value.rooms.map((r, i) => (
            <RoomEditor key={r.id} room={r} index={i} count={value.rooms.length} update={(change) => updateRoom(r.id, change)} onMove={(by) => moveRoom(r.id, by)} onRemove={() => setRemoving(r.id)} editors={editors} />
          ))}
          <Button variant="secondary" disabled={value.rooms.length >= LIMITS.rooms} onClick={() => setValue((v) => ({ ...v, rooms: [...v.rooms, emptyRoom()] }))}>
            Add room
          </Button>
        </section>
        <Card title="Meter readings">
          <ul aria-label="Meters" className="space-y-2">
            {value.meters.map((m, i) => (
              <MeterEditor key={m.id} meter={m} index={i} update={(change) => updateMeter(m.id, change)} onRemove={() => setValue((v) => ({ ...v, meters: v.meters.filter((x) => x.id !== m.id) }))} editors={editors} />
            ))}
          </ul>
          <Button variant="secondary" className="mt-2" disabled={value.meters.length >= LIMITS.meters} onClick={() => setValue((v) => ({ ...v, meters: [...v.meters, emptyMeter()] }))}>
            Add meter
          </Button>
        </Card>
      </fieldset>
      {problems.length > 0 && (
        <ul role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {!conflict && save.error ? (
        <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
          {firstMessage(save.error) ?? "Could not save the draft"}
        </p>
      ) : null}
      {anyBlocked && <p className="text-sm text-body">Wait for your photos to finish uploading, or remove any that failed, before you save.</p>}
      <p role="status" className="sr-only">
        {announcement}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" loading={save.isPending && !publishing} disabled={anyBlocked || start.isPending} onClick={onSave}>
          Save draft
        </Button>
        <Button disabled={anyBlocked || save.isPending || start.isPending} onClick={onPublish}>
          Publish
        </Button>
      </div>
      {publishing && (
        <PublishDialog
          inspection={inspection}
          version={nextVersion}
          saving={publish.isPending}
          error={publish.error ?? null}
          onPublish={(body) => publish.mutate(body)}
          onClose={() => {
            setPublishing(false);
            publish.reset();
          }}
        />
      )}
      {roomToRemove && (
        <Dialog open title="Remove room?" onClose={() => setRemoving(null)}>
          <p>{`${roomToRemove.name || "This room"} and its observations will be removed from the draft.`}</p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setRemoving(null)}>
              Keep room
            </Button>
            <Button
              onClick={() => {
                setValue((v) => ({ ...v, rooms: v.rooms.filter((r) => r.id !== removing) }));
                setRemoving(null);
              }}
            >
              Remove room
            </Button>
          </div>
        </Dialog>
      )}
      {confirming === "start" && (
        <Dialog open title="Replace your unsaved changes?" onClose={() => setConfirming(null)}>
          <p>Starting from the last report replaces the draft, including the changes you have not saved.</p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setConfirming(null)}>
              Keep my changes
            </Button>
            <Button
              onClick={() => {
                setConfirming(null);
                start.mutate();
              }}
            >
              Replace
            </Button>
          </div>
        </Dialog>
      )}
      {confirming === "reload" && (
        <Dialog open title="Reload the draft?" onClose={() => setConfirming(null)}>
          <p>
            Your unsaved changes will be replaced by the latest saved draft. Copy anything you want to keep first.
            {anyBlocked ? " Photos that are still uploading will be lost." : ""}
          </p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setConfirming(null)}>
              Keep editing
            </Button>
            <Button
              onClick={() => {
                setConfirming(null);
                reload();
              }}
            >
              Reload
            </Button>
          </div>
        </Dialog>
      )}
      {guard.leaving && (
        <Dialog open title="Leave without saving?" onClose={guard.stay}>
          <p>Your changes to the draft have not been saved.</p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={guard.stay}>
              Stay
            </Button>
            <Button onClick={guard.leave}>Leave</Button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
