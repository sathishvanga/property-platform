import { Link } from "react-router-dom";
import { errorText } from "@/api/errors";
import { formatDate, formatMoney } from "@/lib/format";
import { Badge, Button, Card, KeyValue, Spinner } from "@/ui";
import { useRentAccount, useRentSummary, type RentAccount } from "./queries";

const LINK = "text-sm font-semibold text-primary";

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

/** Home for the managing side: this month's figures over every tracked tenancy (server totals,
 * never added up from one page), and how many active tenancies are not tracked. */
export function HomeRentCard() {
  const query = useRentSummary();
  return (
    <Card title="Rent this month">
      {query.isPending ? (
        <Spinner />
      ) : query.isError ? (
        <div className="space-y-2">
          <p className="text-sm text-body">{errorText(query.error, "Couldn't load the rent figures.")}</p>
          <Button variant="secondary" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : (
        <div className="space-y-2">
          <KeyValue
            rows={[
              { label: "Expected", value: formatMoney(query.data.expected_pence) },
              { label: "Received", value: formatMoney(query.data.received_pence) },
              { label: "In arrears", value: formatMoney(query.data.outstanding_pence) },
            ]}
          />
          <p className="text-xs text-body">
            Across {query.data.tracked} tracked {query.data.tracked === 1 ? "tenancy" : "tenancies"}.
            {query.data.untracked > 0 &&
              ` ${query.data.untracked} active ${query.data.untracked === 1 ? "tenancy is" : "tenancies are"} not tracked.`}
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
        </div>
      )}
    </Card>
  );
}
