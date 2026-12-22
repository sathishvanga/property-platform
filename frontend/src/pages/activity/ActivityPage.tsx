import { useState } from "react";
import { londonTodayIso } from "@/lib/format";
import { Card, DateField, PageHeader, SelectField } from "@/ui";
import { ActivityList } from "./ActivityList";
import { CATEGORY_OPTIONS } from "./links";
import type { ActivityCategory } from "./queries";

const DATE_ORDER = "The start date must be on or before the end date";

/** The Activity page (spec 7b, section 6): everything the viewer may see, newest first. */
export function ActivityPage() {
  const [category, setCategory] = useState<"" | ActivityCategory>("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const reversed = !!dateFrom && !!dateTo && dateFrom > dateTo;
  const filtered = !!(category || dateFrom || dateTo);
  const today = londonTodayIso();
  return (
    <div className="space-y-4">
      <PageHeader title="Activity" subtitle="Recent changes to the properties and tenancies you can see" />
      <div className="grid gap-3 md:grid-cols-3">
        <SelectField
          label="Type"
          name="category"
          value={category}
          onChange={(v) => setCategory(v as "" | ActivityCategory)}
          options={CATEGORY_OPTIONS}
        />
        <DateField label="From" name="date_from" value={dateFrom} max={today} onChange={setDateFrom} error={reversed ? DATE_ORDER : undefined} />
        <DateField label="To" name="date_to" value={dateTo} max={today} onChange={setDateTo} />
      </div>
      <Card>
        {reversed ? (
          <p className="text-sm text-body">Choose a start date on or before the end date.</p>
        ) : (
          <ActivityList
            scope={{ category: category || undefined, dateFrom, dateTo }}
            empty={filtered ? "Nothing matches these filters." : "No activity yet."}
          />
        )}
      </Card>
    </div>
  );
}
