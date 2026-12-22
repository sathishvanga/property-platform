import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { EmptyState, LoadError, PageHeader, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { NotFound } from "../NotFound";
import { useMyTenancies } from "../tenancies/queries";
import { RentPageBody } from "./RentPage";

/** The tenant's Payments menu entry: their rent, chosen by tenancy when they have more than one.
 * Only tenants have the entry; for everyone else the path does not exist. */
export function TenantPayments() {
  const { can, role } = useAuth();
  if (role !== "tenant") return <NotFound />;
  if (!can("rent.view")) return <Forbidden />;
  return <TenantPaymentsBody />;
}

function TenantPaymentsBody() {
  const [selected, setSelected] = useState("");
  const list = useMyTenancies();
  const items = list.data ?? [];
  const [params] = useSearchParams();
  // An activity link names the tenancy (`?tenancy=`); one the tenant is not on is ignored.
  const asked = params.get("tenancy");
  const fromLink = items.find((i) => i.id === asked)?.id;
  const tenancyId = selected || fromLink || items[0]?.id || "";

  if (list.isPending) return <Spinner />;
  if (list.data === undefined) return <LoadError error={list.error} thing="rent record" onRetry={() => void list.refetch()} />;
  if (items.length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="Payments" />
        <EmptyState title="You don't have a current tenancy" text="When your landlord or agency starts your tenancy, its details appear here." />
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {items.length > 1 && (
        <SelectField
          label="Tenancy"
          name="tenancy"
          value={tenancyId}
          onChange={setSelected}
          options={items.map((i) => ({ value: i.id, label: i.status === "ended" ? `${i.property_address} (ended)` : i.property_address }))}
        />
      )}
      <RentPageBody key={tenancyId} tenancyId={tenancyId} title="Payments" showBack={false} />
    </div>
  );
}
