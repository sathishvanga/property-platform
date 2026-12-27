import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatDateTime } from "@/lib/format";
import { Badge, Button, Card, KeyValue, LoadError, Spinner } from "@/ui";
import { DepositReturnCard } from "./DepositReturn";
import { GIVEN_BY_LABELS, NOT_RECORDED, NOTICE_NOT_CHECKED } from "./labels";
import { ForwardingDialog, MoveOutDetailsDialog } from "./MoveOutDialogs";
import { RecordNoticeDialog, WithdrawNoticeDialog } from "./NoticeDialogs";
import { useMoveOut, type MoveOut } from "./queries";

type Tenancy = components["schemas"]["TenancyOut"];
type Open = "" | "notice" | "withdraw" | "details" | "forwarding";

const ACTION = "inline-flex min-h-11 items-center text-sm font-semibold text-primary";

function text(value: string): ReactNode {
  return <span className="whitespace-pre-wrap">{value}</span>;
}

function dated(date: string | null, extra: string): ReactNode {
  if (!date && !extra) return NOT_RECORDED;
  return text([date ? formatDate(date) : null, extra || null].filter(Boolean).join(" · "));
}

function noticeRows(m: MoveOut) {
  const n = m.notice;
  if (!n) return [];
  return [
    { label: "Notice", value: `Given by ${GIVEN_BY_LABELS[n.given_by].toLowerCase()} on ${formatDate(n.given_on)}` },
    { label: "Last day in the notice", value: formatDate(n.last_day) },
    ...(n.note ? [{ label: "Notice note", value: text(n.note) }] : []),
    { label: "Recorded by", value: n.recorded_by ? `${n.recorded_by}, ${formatDateTime(n.recorded_at)}` : formatDateTime(n.recorded_at) },
  ];
}

function CheckOut({ m, tenancy }: { m: MoveOut; tenancy: Tenancy }) {
  const { can } = useAuth();
  const c = m.check_out;
  if (!c) {
    return tenancy.status === "active" && can("inspections.manage") ? (
      <Link className={ACTION} to={`/inspections/new?property=${tenancy.property_id}&tenancy=${tenancy.id}`}>
        Schedule an inspection
      </Link>
    ) : (
      <>{NOT_RECORDED}</>
    );
  }
  const when = c.completed_at ? `completed ${formatDate(c.completed_at)}` : c.planned_on ? `planned for ${formatDate(c.planned_on)}` : "";
  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-x-2">
      <Link className="text-primary underline" to={`/inspections/${c.inspection_id}`}>
        {c.reference}
      </Link>
      {when && <span>{when}</span>}
    </span>
  );
}

function itemRows(m: MoveOut, tenancy: Tenancy) {
  return [
    { label: "Last day", value: m.last_day ? formatDate(m.last_day) : NOT_RECORDED },
    { label: "Move-out date", value: m.move_out_on ? formatDate(m.move_out_on) : NOT_RECORDED },
    { label: "Check-out inspection", value: <CheckOut m={m} tenancy={tenancy} /> },
    { label: "Final meter readings", value: dated(m.meters_read_on, m.meter_readings) },
    { label: "Keys returned", value: dated(m.keys_returned_on, m.keys_note) },
    ...(m.forwarding
      ? [
          {
            label: "Forwarding address",
            value: m.forwarding.address ? (
              <span className="whitespace-pre-wrap">
                {m.forwarding.address}
                {m.forwarding.kept_until && <span className="block text-xs font-normal text-body">Kept until {formatDate(m.forwarding.kept_until)}</span>}
              </span>
            ) : m.forwarding.blanked ? (
              "Removed after the time it is kept"
            ) : (
              NOT_RECORDED
            ),
          },
        ]
      : []),
    ...(m.note ? [{ label: "Note", value: text(m.note) }] : []),
  ];
}

/** Spec 9, D28 and D30: notices that no longer apply, dates only, for everyone who sees the card.
 * One replaced because the last day was changed was never withdrawn by anyone, and says so. */
function WithdrawnNotices({ m }: { m: MoveOut }) {
  if (m.withdrawn_notices.length === 0) return null;
  return (
    <p className="text-xs text-body">
      Earlier notices:{" "}
      {m.withdrawn_notices
        .map((n) => `given ${formatDate(n.given_on)}, last day ${formatDate(n.last_day)}, ${n.replaced ? "last day changed on" : "withdrawn"} ${formatDate(n.withdrawn_on)}`)
        .join("; ")}
    </p>
  );
}

/** Spec 9, D10 to D13 and D22: the Move-out card, then the Deposit return card beside it. */
export function MoveOutCard({ tenancy, empty = false }: { tenancy: Tenancy; empty?: boolean }) {
  const { role } = useAuth();
  const tenantView = roleGroup(role) === "tenant";
  const query = useMoveOut(tenancy.id);
  const [open, setOpen] = useState<Open>("");
  const m = query.data;
  const close = () => setOpen("");
  if (query.isPending) {
    return (
      <Card title="Move-out">
        <Spinner />
      </Card>
    );
  }
  if (!m) {
    return (
      <Card title="Move-out">
        <LoadError error={query.error} thing="move-out record" onRetry={() => void query.refetch()} />
      </Card>
    );
  }
  // Before a last day there is nothing to show anyone but the managing side, who can record a
  // notice; unless a notice was withdrawn, which everyone who sees the tenancy may read (D30).
  const nothingYet = !m.renewed && !m.open && !m.archived && m.tenancy_status === "active" && !m.notice && !m.can_record_notice;
  if (nothingYet && m.withdrawn_notices.length === 0) {
    // `empty`: the card is a section of its own, which must say something.
    return empty ? <Card title="Move-out"><p className="text-sm text-body">No last day is set for this tenancy. When one is, what to do and by when appears here.</p></Card> : null;
  }
  const unshared = m.check_out !== null && m.check_out.status === "completed" && !m.check_out.shared_with_tenants;
  return (
    <>
      <Card title="Move-out">
        {m.renewed ? (
          <div className="space-y-3">
            <p className="text-sm text-body">This tenancy was renewed: nobody is moving out.</p>
            {/* Left by a renewal activated before a renewal withdrew the notice itself (spec 9, D34). */}
            {m.notice && (
              <p className="text-sm text-body">
                The notice given on {formatDate(m.notice.given_on)}, last day {formatDate(m.notice.last_day)}, no longer applies.
              </p>
            )}
            <WithdrawnNotices m={m} />
          </div>
        ) : (
          <div className="space-y-3">
            {m.notice ? (
              <>
                <KeyValue rows={noticeRows(m)} />
                <p className="text-xs text-body">
                  The notice period on record is {m.notice_period_days} days. {NOTICE_NOT_CHECKED}
                </p>
              </>
            ) : (
              <p className="text-sm text-body">
                {m.last_day && m.withdrawn_notices.some((n) => n.replaced) ? "The last day was changed after the notice was given." : "No notice recorded"}
              </p>
            )}
            <WithdrawnNotices m={m} />
            {(m.open || m.archived || m.tenancy_status === "ended") && <KeyValue rows={itemRows(m, tenancy)} />}
            {unshared && !tenantView && (
              <p className="text-sm">
                <Badge tone="amber">The check-out report has not been shared with the tenants.</Badge>
              </p>
            )}
            {m.updated_by && m.updated_at ? (
              <p className="text-xs text-body">
                Last changed by {m.updated_by}, {formatDateTime(m.updated_at)}
              </p>
            ) : (
              m.updated_on && <p className="text-xs text-body">Updated {formatDate(m.updated_on)}</p>
            )}
            {(m.can_record_notice || m.can_withdraw_notice || m.can_edit || m.can_give_address) && (
              <div className="flex flex-col gap-2 md:flex-row md:flex-wrap">
                {m.can_record_notice && (
                  <Button variant={m.last_day ? "secondary" : "primary"} className="w-full md:w-auto" onClick={() => setOpen("notice")}>
                    Record notice
                  </Button>
                )}
                {m.can_withdraw_notice && (
                  <Button variant="secondary" className="w-full md:w-auto" onClick={() => setOpen("withdraw")}>
                    Withdraw notice
                  </Button>
                )}
                {m.can_edit && (
                  <Button variant="secondary" className="w-full md:w-auto" onClick={() => setOpen("details")}>
                    Edit move-out details
                  </Button>
                )}
                {m.can_give_address && (
                  <Button variant="secondary" className="w-full md:w-auto" onClick={() => setOpen("forwarding")}>
                    {tenantView && !m.forwarding?.address ? "Give a forwarding address" : "Forwarding address"}
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
        {open === "notice" && <RecordNoticeDialog moveOut={m} startDate={tenancy.start_date} onClose={close} />}
        {open === "withdraw" && <WithdrawNoticeDialog moveOut={m} onClose={close} />}
        {open === "details" && <MoveOutDetailsDialog moveOut={m} onClose={close} />}
        {open === "forwarding" && <ForwardingDialog moveOut={m} onClose={close} />}
      </Card>
      {m.deposit && (!m.renewed || m.deposit.carried_over_to_renewal) &&<DepositReturnCard moveOut={m} />}
    </>
  );
}
