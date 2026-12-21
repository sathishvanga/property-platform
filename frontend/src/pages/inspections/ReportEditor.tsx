import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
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

/** Asks "Leave without saving?" before a link takes the person away from unsaved changes, and
 * lets the browser warn before the tab closes. */
function useLeaveGuard(dirty: boolean): { leaving: string | null; stay: () => void; leave: () => void } {
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState<string | null>(null);
  useEffect(() => {
    if (!dirty) return;
    const onClick = (e: MouseEvent) => {
      const link = (e.target as HTMLElement | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!link || link.target === "_blank" || e.defaultPrevented) return;
      const url = new URL(link.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      e.preventDefault();
      e.stopPropagation();
      setLeaving(`${url.pathname}${url.search}`);
    };
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    document.addEventListener("click", onClick, true);
    window.addEventListener("beforeunload", onUnload);
    return () => {
      document.removeEventListener("click", onClick, true);
      window.removeEventListener("beforeunload", onUnload);
    };
  }, [dirty]);
  return {
    leaving,
    stay: () => setLeaving(null),
    leave: () => {
      const to = leaving;
      setLeaving(null);
      if (to) navigate(to);
    },
  };
}

type Editors = {
  inspectionId: string;
  files: Record<string, FileOut>;
  addFile: (f: FileOut) => void;
  blockers: (key: string) => (blocked: boolean) => void;
};

function ObservationEditor({ value, onChange, onRemove, editors }: { value: Observation; onChange: (o: Observation) => void; onRemove: () => void; editors: Editors }) {
  return (
    <li className="space-y-2 rounded-xl border border-line p-3">
      <TextArea label="What did you see?" name={`observation-${value.id}`} value={value.text} onChange={(text) => onChange({ ...value, text })} maxLength={LIMITS.observation} rows={2} required />
      <SelectField label="Severity" name={`severity-${value.id}`} value={value.severity} onChange={(v) => onChange({ ...value, severity: v as Observation["severity"] })} options={options(labelsOf(SEVERITIES))} />
      <CheckboxField label="Needs follow-up" name={`follow-up-${value.id}`} checked={value.follow_up} onChange={(follow_up) => onChange({ ...value, follow_up })} />
      <PhotoField
        inspectionId={editors.inspectionId}
        label="Observation photos"
        ids={value.photo_ids}
        files={editors.files}
        max={LIMITS.observationPhotos}
        onAdd={(f) => {
          editors.addFile(f);
          onChange({ ...value, photo_ids: [...value.photo_ids, f.id] });
        }}
        onRemove={(id) => onChange({ ...value, photo_ids: value.photo_ids.filter((x) => x !== id) })}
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
  onChange,
  onMove,
  onRemove,
  editors,
}: {
  room: Room;
  index: number;
  count: number;
  onChange: (r: Room) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
  editors: Editors;
}) {
  const title = room.name.trim() || `Room ${index + 1}`;
  const setObservation = (i: number, o: Observation) => onChange({ ...room, observations: room.observations.map((x, j) => (j === i ? o : x)) });
  return (
    <details open className="rounded-card border border-line bg-white p-4">
      <summary className="min-h-11 cursor-pointer text-sm font-semibold text-navy">{title}</summary>
      <div className="mt-3 space-y-3">
        <TextField label="Room name" name={`room-name-${room.id}`} value={room.name} onChange={(name) => onChange({ ...room, name })} maxLength={LIMITS.roomName} required />
        <SelectField
          label="Condition"
          name={`condition-${room.id}`}
          value={room.condition ?? ""}
          onChange={(v) => onChange({ ...room, condition: (v || null) as Room["condition"] })}
          options={[{ value: "", label: "Choose a condition" }, ...options(labelsOf(CONDITIONS))]}
        />
        <TextArea label="Notes" name={`notes-${room.id}`} value={room.notes} onChange={(notes) => onChange({ ...room, notes })} maxLength={LIMITS.text} rows={3} />
        <TextArea label="Inventory changes" name={`inventory-${room.id}`} value={room.inventory_changes} onChange={(v) => onChange({ ...room, inventory_changes: v })} maxLength={LIMITS.text} rows={2} />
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
              onChange({ ...room, photo_ids: [...room.photo_ids, f.id] });
            }}
            onRemove={(id) => onChange({ ...room, photo_ids: room.photo_ids.filter((x) => x !== id) })}
            onBlocking={editors.blockers(`r-${room.id}`)}
          />
        </div>
        <div>
          <p className="text-sm font-semibold text-navy">Observations</p>
          <ul aria-label={`${title} observations`} className="mt-2 space-y-2">
            {room.observations.map((o, i) => (
              <ObservationEditor
                key={o.id}
                value={o}
                onChange={(next) => setObservation(i, next)}
                onRemove={() => onChange({ ...room, observations: room.observations.filter((x) => x.id !== o.id) })}
                editors={editors}
              />
            ))}
          </ul>
          <Button
            variant="secondary"
            className="mt-2"
            disabled={room.observations.length >= LIMITS.observations}
            onClick={() => onChange({ ...room, observations: [...room.observations, emptyObservation()] })}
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

function MeterEditor({ meter, index, onChange, onRemove, editors }: { meter: Meter; index: number; onChange: (m: Meter) => void; onRemove: () => void; editors: Editors }) {
  return (
    <li className="space-y-2 rounded-xl border border-line p-3">
      <p className="text-sm font-semibold text-navy">{`Meter ${index + 1}`}</p>
      <SelectField label="Type" name={`meter-type-${meter.id}`} value={meter.type} onChange={(v) => onChange({ ...meter, type: v as Meter["type"] })} options={options(METER_TYPES)} />
      <div className="grid gap-3 md:grid-cols-2">
        <TextField label="Label" name={`meter-label-${meter.id}`} value={meter.label} onChange={(label) => onChange({ ...meter, label })} maxLength={80} />
        <TextField label="Serial number" name={`meter-serial-${meter.id}`} value={meter.serial} onChange={(serial) => onChange({ ...meter, serial })} maxLength={40} />
        <TextField label="Reading" name={`meter-reading-${meter.id}`} value={meter.reading} onChange={(reading) => onChange({ ...meter, reading })} maxLength={20} inputMode="decimal" />
        <TextField label="Unit" name={`meter-unit-${meter.id}`} value={meter.unit} onChange={(unit) => onChange({ ...meter, unit })} maxLength={10} />
      </div>
      <PhotoField
        inspectionId={editors.inspectionId}
        label={`Meter ${index + 1} photo`}
        ids={meter.photo_id ? [meter.photo_id] : []}
        files={editors.files}
        max={1}
        onAdd={(f) => {
          editors.addFile(f);
          onChange({ ...meter, photo_id: f.id });
        }}
        onRemove={() => onChange({ ...meter, photo_id: null })}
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
  const needsNote = version >= 2;
  return (
    <Dialog open title={`Publish version ${version}?`} onClose={onClose}>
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
          <TextArea label="What changed?" name="change_note" value={note} onChange={setNote} maxLength={1000} rows={3} required error={problem ?? fieldErrors(error).change_note} />
        )}
        {inspection.tenancy_id && <CheckboxField label="Share with the tenants" name="share_with_tenants" checked={share} onChange={setShare} />}
        <p role="note" className="text-xs text-body">Published versions cannot be changed. Corrections are published as a new version.</p>
        <FormError error={fieldErrors(error).change_note ? null : error} fallback="Could not publish the report" />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={saving}>
            {`Publish version ${version}`}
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
  const dirty = JSON.stringify(value) !== saved;
  const guard = useLeaveGuard(dirty);
  const anyBlocked = Object.values(blocked).some(Boolean);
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
  };
  const save = useMutation({
    mutationFn: async (d: Draft) =>
      unwrap(await api.PUT("/api/v1/inspections/{inspection_id}/draft", { params: { path: { inspection_id: inspection.id } }, body: toBody(d) })),
    onSuccess: (next) => {
      accept(next);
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
      navigate(`/inspections/${inspection.id}`);
    },
  });
  const conflict = [save.error, start.error, publish.error].find((e) => e instanceof ApiError && e.problem.status === 409) as ApiError | undefined;
  const setRoom = (i: number, r: Room) => setValue((v) => ({ ...v, rooms: v.rooms.map((x, j) => (j === i ? r : x)) }));
  const moveRoom = (i: number, by: number) =>
    setValue((v) => {
      const rooms = [...v.rooms];
      const [room] = rooms.splice(i, 1);
      rooms.splice(i + by, 0, room);
      return { ...v, rooms };
    });
  const setMeter = (i: number, m: Meter) => setValue((v) => ({ ...v, meters: v.meters.map((x, j) => (j === i ? m : x)) }));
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
          <Button variant="secondary" onClick={reload}>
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
            <Button variant="secondary" loading={start.isPending} onClick={() => start.mutate()}>
              Start from the last report
            </Button>
          </div>
          <p className="mt-2 text-xs text-body">This replaces the rooms in the draft. Photos and observations are not copied.</p>
          <FormError error={start.error && !conflict ? start.error : null} fallback="Could not copy the last report" />
        </Card>
      )}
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
          <RoomEditor key={r.id} room={r} index={i} count={value.rooms.length} onChange={(next) => setRoom(i, next)} onMove={(by) => moveRoom(i, by)} onRemove={() => setRemoving(r.id)} editors={editors} />
        ))}
        <Button variant="secondary" disabled={value.rooms.length >= LIMITS.rooms} onClick={() => setValue((v) => ({ ...v, rooms: [...v.rooms, emptyRoom()] }))}>
          Add room
        </Button>
      </section>
      <Card title="Meter readings">
        <ul aria-label="Meters" className="space-y-2">
          {value.meters.map((m, i) => (
            <MeterEditor key={m.id} meter={m} index={i} onChange={(next) => setMeter(i, next)} onRemove={() => setValue((v) => ({ ...v, meters: v.meters.filter((x) => x.id !== m.id) }))} editors={editors} />
          ))}
        </ul>
        <Button variant="secondary" className="mt-2" disabled={value.meters.length >= LIMITS.meters} onClick={() => setValue((v) => ({ ...v, meters: [...v.meters, emptyMeter()] }))}>
          Add meter
        </Button>
      </Card>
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
        <Button variant="secondary" loading={save.isPending && !publishing} disabled={anyBlocked} onClick={onSave}>
          Save draft
        </Button>
        <Button disabled={anyBlocked} onClick={onPublish}>
          Publish
        </Button>
      </div>
      {publishing && (
        <PublishDialog
          inspection={inspection}
          version={out.next_version}
          saving={publish.isPending}
          error={conflict ? null : (publish.error ?? null)}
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
