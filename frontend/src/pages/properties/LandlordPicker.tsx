import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap, type FieldErrors } from "@/api/errors";
import { isEmail } from "@/lib/validation";
import { SelectField, TextField } from "@/ui";

type LandlordAddIn = components["schemas"]["LandlordAddIn"];
type MemberOut = components["schemas"]["MemberOut"];

export type LandlordChoice = { mode: "existing"; userId: string } | { mode: "invite"; fullName: string; email: string };
export const EMPTY_LANDLORD: LandlordChoice = { mode: "existing", userId: "" };
type InviteChoice = Extract<LandlordChoice, { mode: "invite" }>;
export const EMPTY_INVITE: InviteChoice = { mode: "invite", fullName: "", email: "" };

export function landlordBody(c: LandlordChoice): LandlordAddIn {
  return c.mode === "existing"
    ? { user_id: c.userId, invite: null }
    : { user_id: null, invite: { full_name: c.fullName.trim(), email: c.email.trim() } };
}

export function validateLandlord(c: LandlordChoice, prefix: string): FieldErrors {
  const p = prefix ? `${prefix}.` : "";
  if (c.mode === "existing") return c.userId ? {} : { [`${p}user_id`]: "Choose a landlord" };
  const errors: FieldErrors = {};
  if (!c.fullName.trim()) errors[`${p}invite.full_name`] = "Enter the landlord's full name";
  if (!isEmail(c.email)) errors[`${p}invite.email`] = "Enter a valid email address, like name@example.com";
  return errors;
}

/** Reads GET /members, which needs staff.view: owners do not hold it, so they pass enabled=false. */
export function useAgencyMembers(enabled = true) {
  return useQuery({
    queryKey: ["members", "all"],
    enabled,
    queryFn: async () => {
      const all: MemberOut[] = [];
      let cursor: string | null = null;
      do {
        const page: { items: MemberOut[]; next_cursor: string | null } = unwrap(await api.GET("/api/v1/members", { params: { query: { limit: 100, cursor } } }));
        all.push(...page.items);
        cursor = page.next_cursor;
      } while (cursor);
      return all;
    },
  });
}

export function LandlordPicker({
  value, onChange, errors, prefix, excludeUserIds = [], inviteOnly = false,
}: {
  value: LandlordChoice;
  onChange: (c: LandlordChoice) => void;
  errors: FieldErrors;
  prefix: string;
  excludeUserIds?: string[];
  /** Owners cannot list members (no staff.view): they can only invite, by name and email. */
  inviteOnly?: boolean;
}) {
  const members = useAgencyMembers(!inviteOnly);
  const p = prefix ? `${prefix}.` : "";
  const landlords = (members.data ?? []).filter(
    (m) => m.role === "landlord" && m.status !== "removed" && !excludeUserIds.includes(m.user_id),
  );
  const placeholder = members.isPending ? "Loading landlords" : members.isError ? "Landlords unavailable" : landlords.length > 0 ? "Choose a landlord" : "No landlords yet - invite one instead";
  if (inviteOnly) {
    return (
      <fieldset className="space-y-3">
        <legend className="text-sm font-semibold text-navy">Landlord</legend>
        <InviteFields value={value.mode === "invite" ? value : EMPTY_INVITE} onChange={onChange} errors={errors} p={p} />
      </fieldset>
    );
  }
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-semibold text-navy">Landlord</legend>
      <SelectField
        label="How to add the landlord"
        name={`${p}mode`}
        value={value.mode}
        onChange={(mode) => onChange(mode === "invite" ? EMPTY_INVITE : EMPTY_LANDLORD)}
        options={[
          { value: "existing", label: "Choose an existing landlord" },
          { value: "invite", label: "Invite a new landlord" },
        ]}
      />
      {members.isError && value.mode === "existing" && (
        <p role="alert" className="text-sm font-medium text-red-700">
          Could not load your landlords. Try again later, or invite a new landlord instead.
        </p>
      )}
      {value.mode === "existing" ? (
        <SelectField
          label="Existing landlord"
          name={`${p}user_id`}
          value={value.userId}
          onChange={(userId) => onChange({ mode: "existing", userId })}
          options={[{ value: "", label: placeholder }, ...landlords.map((m) => ({ value: m.user_id, label: `${m.full_name} (${m.email})` }))]}
          error={errors[`${p}user_id`]}
          required
        />
      ) : (
        <InviteFields value={value} onChange={onChange} errors={errors} p={p} />
      )}
    </fieldset>
  );
}

function InviteFields({ value, onChange, errors, p }: { value: InviteChoice; onChange: (c: LandlordChoice) => void; errors: FieldErrors; p: string }) {
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <TextField
        label="Landlord's full name"
        name={`${p}invite.full_name`}
        value={value.fullName}
        onChange={(fullName) => onChange({ ...value, fullName })}
        error={errors[`${p}invite.full_name`]}
        maxLength={200}
        autoComplete="off"
        required
      />
      <TextField
        label="Landlord's email"
        name={`${p}invite.email`}
        type="email"
        inputMode="email"
        value={value.email}
        onChange={(email) => onChange({ ...value, email })}
        error={errors[`${p}invite.email`]}
        hint="They will get an invitation to sign in."
        autoComplete="off"
        required
      />
    </div>
  );
}
