import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { formatDate } from "@/lib/format";
import { Badge, Button, Card, Dialog, FormError, LoadError, PageHeader, Spinner } from "@/ui";
import { Thumbnail } from "../cases/FileGallery";
import { CommentBox } from "./CommentBox";
import { METER_TYPES, type FileOut, type Meter, type Room } from "./draft";
import { ACKNOWLEDGE_MEANING, CONDITIONS, SEVERITIES, TENANT_PRESENT } from "./labels";
import { photoDates } from "./PhotoField";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

type Report = NonNullable<ReturnType<typeof useReport>["data"]>;

function useReport(id: string, version: number) {
  return useQuery({
    queryKey: [...inspectionKey(id), "reports", version],
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/inspections/{inspection_id}/reports/{version}", { params: { path: { inspection_id: id, version } } })),
  });
}

function Photos({ ids, files, label }: { ids: string[]; files: Record<string, FileOut>; label: string }) {
  const shown = ids.filter((id) => files[id]);
  if (shown.length === 0) return null;
  return (
    <ul aria-label={label} className="mt-2 grid gap-2 sm:grid-cols-2">
      {shown.map((id) => (
        <li key={id} className="flex items-center gap-3 rounded-xl border border-line p-2 text-xs text-body">
          {files[id].has_thumbnail && <Thumbnail file={files[id]} />}
          <span>
            {photoDates(files[id]).map((line) => (
              <span key={line} className="block">{line}</span>
            ))}
          </span>
        </li>
      ))}
    </ul>
  );
}

function RoomSection({ room, files }: { room: Room; files: Record<string, FileOut> }) {
  const [condition, tone] = CONDITIONS[room.condition ?? ""] ?? ["", "gray"];
  return (
    <section aria-label={room.name} className="rounded-card border border-line bg-white p-4 print:break-inside-avoid">
      <h2 className="flex flex-wrap items-center gap-2 text-base font-bold text-navy">
        {room.name}
        {condition && <Badge tone={tone}>{condition}</Badge>}
      </h2>
      {room.notes && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-navy">{room.notes}</p>}
      {room.inventory_changes && <p className="mt-2 whitespace-pre-wrap break-words text-sm text-body">{`Inventory changes: ${room.inventory_changes}`}</p>}
      <Photos ids={room.photo_ids} files={files} label={`${room.name} photos`} />
      {room.observations.length > 0 && (
        <ul aria-label={`${room.name} observations`} className="mt-3 space-y-2">
          {room.observations.map((o) => {
            const [severity, sTone] = SEVERITIES[o.severity] ?? [o.severity, "gray"];
            return (
              <li key={o.id} className="rounded-xl bg-surface p-3 text-sm">
                <p className="flex flex-wrap items-center gap-2">
                  <Badge tone={sTone}>{severity}</Badge>
                  {o.follow_up && <span className="text-xs font-semibold text-body">Needs follow-up</span>}
                </p>
                <p className="mt-1 whitespace-pre-wrap break-words text-navy">{o.text}</p>
                <Photos ids={o.photo_ids} files={files} label="Observation photos" />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Meters({ meters }: { meters: Meter[] }) {
  if (meters.length === 0) return null;
  return (
    <Card title="Meter readings">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-body">
          <tr>
            <th className="py-1">Type</th>
            <th className="py-1">Label</th>
            <th className="py-1">Serial number</th>
            <th className="py-1">Reading</th>
          </tr>
        </thead>
        <tbody>
          {meters.map((m) => (
            <tr key={m.id} className="border-t border-line">
              <td className="py-1">{METER_TYPES[m.type] ?? m.type}</td>
              <td className="py-1">{m.label}</td>
              <td className="py-1">{m.serial}</td>
              <td className="py-1">{`${m.reading}${m.unit ? ` ${m.unit}` : ""}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function AcknowledgeBox({ inspection, report, onDone }: { inspection: Inspection; report: Report; onDone: () => Promise<void> }) {
  const acknowledge = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/reports/{version}/acknowledge", {
          params: { path: { inspection_id: inspection.id, version: report.version } },
        }),
      ),
    onSuccess: onDone,
  });
  if (report.my_acknowledgement) {
    return (
      <Card>
        <p role="status" className="text-sm text-navy">{`You acknowledged this version on ${formatDate(report.my_acknowledgement)}`}</p>
      </Card>
    );
  }
  if (!report.can_acknowledge) return null;
  return (
    <Card title="I have read this report">
      {inspection.level === "tenant" && (
        <p className="text-sm text-body">{ACKNOWLEDGE_MEANING}</p>
      )}
      <FormError error={acknowledge.error} fallback="Could not acknowledge the report" />
      <Button className="mt-3 print:hidden" loading={acknowledge.isPending} onClick={() => acknowledge.mutate()}>
        Acknowledge
      </Button>
    </Card>
  );
}

function ShareBox({ inspection, report, onDone }: { inspection: Inspection; report: Report; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const share = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/reports/{version}/share", {
          params: { path: { inspection_id: inspection.id, version: report.version } },
        }),
      ),
    onSuccess: async () => {
      setAsking(false);
      await onDone();
    },
  });
  return (
    <>
      <Button variant="secondary" className="print:hidden" onClick={() => setAsking(true)}>
        Share with the tenants
      </Button>
      {asking && (
        <Dialog open title="Share with the tenants" onClose={() => setAsking(false)}>
          <p>The tenants will be able to read this version. This cannot be undone.</p>
          <FormError error={share.error} fallback="Could not share the report" />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setAsking(false)}>
              Cancel
            </Button>
            <Button loading={share.isPending} onClick={() => share.mutate()}>
              Share version {report.version}
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

/** One published version (spec 8b, section 11), as the reader may see it. */
export function ReportView() {
  const { inspectionId = "", version = "1" } = useParams();
  const number = Number(version);
  const refresh = useRefreshInspections();
  const inspection = useQuery({
    queryKey: inspectionKey(inspectionId),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: inspectionId } } })),
  });
  const report = useReport(inspectionId, number);
  const versions = useQuery({
    queryKey: [...inspectionKey(inspectionId), "reports"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}/reports", { params: { path: { inspection_id: inspectionId } } })),
  });
  if (inspection.isPending || report.isPending) return <Spinner />;
  if (inspection.error) return <LoadError error={inspection.error} thing="inspection" onRetry={() => void inspection.refetch()} />;
  if (report.error) return <LoadError error={report.error} thing="report" onRetry={() => void report.refetch()} />;
  const i = inspection.data;
  const r = report.data;
  const content = r.content as unknown as { rooms?: Room[]; meters?: Meter[] };
  const files = Object.fromEntries(r.files.map((f) => [f.id, f]));
  const after = async () => {
    await refresh(i.id);
  };
  const others = (versions.data ?? []).map((v) => v.version).sort((a, b) => a - b);
  return (
    <div className="space-y-4">
      <PageHeader title={`Inspection report ${i.reference}, version ${r.version}`} back={`/inspections/${i.id}`} />
      {!r.latest && (
        <div role="note" className="rounded-card border border-line bg-amber-50 p-4 text-sm text-warning">
          A newer version of this report exists
        </div>
      )}
      <Card>
        <dl className="space-y-1 text-sm text-body">
          <div>{`Carried out on ${formatDate(r.conducted_on)}`}</div>
          {r.attendees && <div>{`Attended by: ${r.attendees}`}</div>}
          <div>{`Tenant present: ${TENANT_PRESENT[r.tenant_present] ?? r.tenant_present}`}</div>
          <div>{`Published ${formatDate(r.published_at)}`}</div>
          {r.version >= 2 && r.change_note && <div>{`What changed: ${r.change_note}`}</div>}
        </dl>
        <nav aria-label="Versions" className="mt-3 flex flex-wrap items-center gap-2 text-sm print:hidden">
          <span className="text-body">{`Version ${r.version} of ${r.total_versions}`}</span>
          {others
            .filter((v) => v !== r.version)
            .map((v) => (
              <Link key={v} className="inline-flex min-h-11 items-center font-semibold text-primary" to={`/inspections/${i.id}/reports/${v}`}>
                {`Version ${v}`}
              </Link>
            ))}
        </nav>
        <div className="mt-3 flex flex-wrap gap-2 print:hidden">
          <Button variant="secondary" onClick={() => window.print()}>
            Print
          </Button>
          {r.can_share && <ShareBox inspection={i} report={r} onDone={after} />}
        </div>
      </Card>
      {r.purged ? (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          The content of this report was removed under the retention policy.
        </div>
      ) : (
        <>
          {r.summary && (
            <Card title="Summary">
              <p className="whitespace-pre-wrap break-words text-sm text-navy">{r.summary}</p>
            </Card>
          )}
          {(content.rooms ?? []).map((room) => (
            <RoomSection key={room.id} room={room} files={files} />
          ))}
          <Meters meters={content.meters ?? []} />
        </>
      )}
      <AcknowledgeBox inspection={i} report={r} onDone={after} />
      {i.level === "manage" && r.acknowledgements.length > 0 && (
        <Card title="Acknowledgements">
          <ul className="text-sm text-navy">
            {r.acknowledgements.map((a) => (
              <li key={`${a.name}-${a.acknowledged_at}`}>{`${a.name} (${a.role_label}), ${formatDate(a.acknowledged_at)}`}</li>
            ))}
          </ul>
        </Card>
      )}
      {i.can_comment && !i.purged && (
        <div className="print:hidden">
          <CommentBox inspectionId={i.id} level={i.level} version={r.version} tenantsSeeVersion={r.shared_with_tenants_at !== null} label={i.level === "tenant" ? "Add a comment about this report" : "Add a comment"} onPosted={after} />
        </div>
      )}
    </div>
  );
}
