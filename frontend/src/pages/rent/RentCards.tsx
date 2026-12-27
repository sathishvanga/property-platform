import { Link } from "react-router-dom";
import { errorText } from "@/api/errors";
import { formatDate, formatMoney } from "@/lib/format";
import { Badge, Button, Card, KeyValue, Spinner, TAP_TARGET } from "@/ui";
import { useRentAccount, useRentSummary, type RentAccount } from "./queries";

const LINK = `${TAP_TARGET} text-sm font-semibold text-primary`;

function figures(a: RentAccount) {
  const balance = a.balance_pence ?? 0;
  return [
    {
      label: "Balance",
      value: balance < 0 ? `${formatMoney(-balance)} paid ahead` : formatMoney(balance),
    },
    {
      label: "Arrears",
      value: (a.arrears_pence ?? 0) > 0 ? <Badge tone="red">{formatMoney(a.arrears_pence ?? 0)}</Badge> : "None",
    },
    {
      label: "Next due",
      value: a.next_due_on ? `${formatMoney(a.next_due_pence ?? 0)} on ${formatDate(a.next_due_on)}` : "Nothing scheduled",
    },
  ];
}

function activeTenancies(count: number): string {
  return `${count} active ${count === 1 ? "tenancy is" : "tenancies are"}`;
}

/** The rent card on a tenancy page and on My tenancy. A failed load says so; it never reads as
 * "Rent not tracked" or as zero arrears. */
export function TenancyRentCard({ tenancyId }: { tenancyId: string }) {
  const query = useRentAccount(tenancyId);
  const ledger = `/tenancies/${tenancyId}/rent`;
  return (
    <Card title="Rent">
      {query.isPending ? (
        <Spinner />
      ) : query.isError ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the rent record.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : !query.data.tracked ? (
        <div className="space-y-2">
          <p className="text-sm text-body">Rent not tracked</p>
          {query.data.can_set_up && (
            <Link className={LINK} to={ledger}>
              Set up rent tracking
            </Link>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          <KeyValue rows={figures(query.data)} />
          <Link className={LINK} to={ledger}>
            Open the rent ledger
          </Link>
        </div>
      )}
    </Card>
  );
}

/** Home for the managing side: this month's figures over every tracked tenancy, ended ones
 * included (server totals, never added up from one page), and how many active tenancies are and
 * are not tracked. A failed refetch keeps the figures already loaded. */
export function HomeRentCard({ hideEmpty = false }: { hideEmpty?: boolean }) {
  const query = useRentSummary();
  // On Home, nothing to say before the first tenancy starts.
  if (hideEmpty && query.data && query.data.tracked + query.data.untracked === 0 && query.data.outstanding_pence === 0) return null;
  return (
    <Card title="Rent this month">
      {query.isPending ? (
        <Spinner />
      ) : (
        <div className="space-y-2">
          {query.data && (
            <>
              <KeyValue
                rows={[
                  { label: "Expected", value: formatMoney(query.data.expected_pence) },
                  { label: "Received", value: formatMoney(query.data.received_pence) },
                  { label: "In arrears", value: formatMoney(query.data.outstanding_pence) },
                ]}
              />
              <p className="text-xs text-body">
                {activeTenancies(query.data.tracked)} tracked.
                {query.data.untracked > 0 && ` ${activeTenancies(query.data.untracked)} not tracked.`}
                {" The figures include tenancies that have ended."}
              </p>
              <div className="flex flex-wrap gap-4">
                <Link className={LINK} to="/rent?filter=arrears">
                  See arrears
                </Link>
                {query.data.untracked > 0 && (
                  <Link className={LINK} to="/rent?filter=untracked">
                    Set up tracking
                  </Link>
                )}
              </div>
            </>
          )}
          {query.isError && (
            <>
              <p role="alert" className="text-sm font-medium text-red-700">
                {errorText(query.error, "Couldn't load the rent figures.")}
              </p>
              <Button variant="secondary" onClick={() => void query.refetch()}>
                Retry
              </Button>
            </>
          )}
        </div>
      )}
    </Card>
  );
}
