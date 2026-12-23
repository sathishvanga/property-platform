import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Badge, Button, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { Forbidden } from "../Forbidden";
import { AccessCard, AccessHistoryCard } from "./AccessCard";
import { EraseDialog } from "./EraseDialog";
import { PERSON_KEY } from "./queries";

type PersonOut = components["schemas"]["PersonOut"];

type Blocker = PersonOut["erase_blockers"][number];

// Keyed by the API's own list, so a blocker it gains cannot be left without words here.
const BLOCKERS: Record<Blocker, string> = {
  active_tenancy: "They have an active tenancy with your agency.",
  open_application: "They have an open application.",
  open_viewing: "They have an open viewing. Cancel it first.",
  open_agreement: "They are signing a tenancy agreement that is still in progress.",
  other_agency: "They have access to another agency.",
  staff_member: "They are a member of agency staff.",
  already_erased: "Their personal data has already been erased.",
  owns_workspace_properties: "They manage their own properties. Archive or hand over the properties first.",
  open_complaint: "They have an open complaint. Close it first.",
  platform_operator: "They are a platform operator.",
};

// Owners never see "agency" (overview global constraints).
const OWNER_BLOCKERS: Record<Blocker, string> = {
  ...BLOCKERS,
  active_tenancy: "They have an active tenancy at your properties.",
  staff_member: "They help manage your properties.",
  other_agency: "They also have access to properties managed by someone else.",
};

/** The API's own sentence when it is asked to erase such a person (spec D48): until a person
 * accepts, the workspace holds only the name and email it typed, and has nothing of theirs to erase. */
const NOT_ACCEPTED = "This person has not accepted an invite to this workspace, so their data cannot be erased here. You can remove their access instead.";

export function PersonPage() {
  const { userId = "" } = useParams();
  const { can } = useAuth();
  if (!can("people.view")) return <Forbidden />;
  return <PersonBody userId={userId} canErase={can("personal_data.erase")} />;
}

function LinkList({ items, to }: { items: { id: string; property_address: string; status: string }[]; to: (id: string) => string }) {
  if (items.length === 0) return <p className="text-sm text-body">None.</p>;
  return (
    <ul className="divide-y divide-surface">
      {items.map((i) => (
        <li key={i.id}>
          <Link to={to(i.id)} className="flex min-h-11 items-center gap-3 py-2 hover:bg-surface">
            <span className="min-w-0 flex-1 truncate text-sm font-semibold text-primary">{i.property_address}</span>
            <StatusBadge status={i.status} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

function PersonalDataCard({ person }: { person: PersonOut }) {
  const [open, setOpen] = useState(false);
  const blockers = useSelfManaged() ? OWNER_BLOCKERS : BLOCKERS;
  return (
    <Card title="Personal data">
      {person.can_erase ? (
        <>
          <p className="text-sm text-body">You can erase this person's personal data when they ask, or when you no longer need it.</p>
          <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setOpen(true)}>Erase personal data</Button>
          {open && <EraseDialog person={person} onClose={() => setOpen(false)} />}
        </>
      ) : person.erase_blockers.length === 0 ? (
        // The API names no blocker for a person who has not accepted: any would say something about them.
        <p className="text-sm text-body">{NOT_ACCEPTED}</p>
      ) : (
        <>
          <p className="text-sm text-body">Personal data can't be erased yet:</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-navy">
            {person.erase_blockers.map((b) => <li key={b}>{blockers[b] ?? b}</li>)}
          </ul>
        </>
      )}
      {person.erase_notice && (
        <p className="mt-3 rounded-xl bg-surface px-3 py-2 text-sm text-navy">
          {person.erase_notice}.{person.can_erase ? " Their other personal data can still be erased; the signed agreement is not changed." : ""}
        </p>
      )}
    </Card>
  );
}

function PersonBody({ userId, canErase }: { userId: string; canErase: boolean }) {
  const query = useQuery({
    queryKey: [PERSON_KEY, userId],
    queryFn: async () => unwrap(await api.GET("/api/v1/people/{user_id}", { params: { path: { user_id: userId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="person" onRetry={() => void query.refetch()} />;
  const p = query.data;
  return (
    <div className="space-y-4">
      {/* A person who has not accepted may have no name here yet: the page then goes by their email. */}
      <PageHeader title={p.erased ? "Erased person" : p.full_name || p.email || "No name"} />
      {p.erased && (
        <div className="flex items-center gap-2">
          <Badge tone="gray">Erased</Badge>
          <p className="text-sm text-body">Records are kept without names or contact details.</p>
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <AccessCard person={p} />
        <AccessHistoryCard person={p} />
        <Card title="Contact details">
          {/* The API gives a phone only for a person who has accepted and has one: no row is better than an empty one. */}
          <KeyValue rows={[{ label: "Email", value: p.email ?? "-" }, ...(p.phone ? [{ label: "Phone", value: p.phone }] : [])]} />
        </Card>
        <Card title="Tenancies">
          <LinkList items={p.tenancies} to={(id) => `/tenancies/${id}`} />
        </Card>
        <Card title="Applications">
          <LinkList items={p.applications} to={(id) => `/applications/${id}`} />
        </Card>
        {canErase && !p.erased && <PersonalDataCard person={p} />}
      </div>
    </div>
  );
}
