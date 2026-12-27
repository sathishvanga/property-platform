import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, Dialog, FormError, SelectField, Spinner, TextArea, TextField } from "@/ui";
import { MAX_BODY, MAX_SUBJECT } from "./labels";
import { useRefreshMessages, type ConversationKind } from "./queries";

export type Preset = { kind: "tenancy"; tenancyId: string } | { kind: "property"; propertyId: string };

/** Which kinds the person can start (spec 6.2): the managing side either kind, tenants about their
 * tenancy, landlords about their property. Applicants reply in conversations the agency starts. */
export function startableKinds(role: string | null, can: (p: string) => boolean): ConversationKind[] {
  if (!can("messages.use")) return [];
  if (can("messages.manage")) return ["tenancy", "property"];
  const group = roleGroup(role);
  if (group === "tenant") return ["tenancy"];
  if (group === "landlord") return ["property"];
  return [];
}

export function canStartConversations(role: string | null, can: (p: string) => boolean): boolean {
  return startableKinds(role, can).length > 0;
}

const KIND_OPTIONS = [
  { value: "tenancy", label: "A tenancy (its tenants)" },
  { value: "property", label: "A property (its landlords)" },
];

function useRecordOptions(kind: ConversationKind, enabled: boolean) {
  return useQuery({
    queryKey: ["conversation-records", kind],
    enabled,
    queryFn: async () => {
      if (kind === "tenancy") {
        const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { limit: 100 } } }));
        return page.items
          .filter((t) => t.status === "draft" || t.status === "active")
          .map((t) => ({ value: t.id, label: `${t.property_address}${t.status === "draft" ? " (draft)" : ""}` }));
      }
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { limit: 100 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
}

/** Start a conversation (spec 7a, section 8). The first message goes with it; files can be attached
 * in the thread once it exists. */
export function NewConversationDialog({ onClose, preset }: { onClose: () => void; preset?: Preset }) {
  const { role, can } = useAuth();
  const kinds = startableKinds(role, can);
  const navigate = useNavigate();
  const refresh = useRefreshMessages();
  const sendOnce = useSendOnce();
  const [kind, setKind] = useState<ConversationKind>(preset?.kind ?? kinds[0] ?? "tenancy");
  const [recordId, setRecordId] = useState(preset ? (preset.kind === "tenancy" ? preset.tenancyId : preset.propertyId) : "");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const options = useRecordOptions(kind, !preset);
  const chosen = recordId || options.data?.[0]?.value || "";

  const create = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/conversations", {
          body: {
            kind,
            tenancy_id: kind === "tenancy" ? chosen : null,
            property_id: kind === "property" ? chosen : null,
            subject,
            body,
          },
        }),
      ),
    onSuccess: async (out) => {
      await refresh(out.id);
      navigate(`/messages/${out.id}`);
    },
  });
  const errors = fieldErrors(create.error);
  const noRecords = !preset && options.data?.length === 0;

  return (
    <Dialog
      open
      panel
      title="New conversation"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={create.isPending} disabled={!chosen} onClick={() => sendOnce(create)}>
            Send
          </Button>
        </>
      }
    >
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); sendOnce(create); }}>
        {!preset && kinds.length > 1 && (
          <SelectField
            label="About"
            name="kind"
            value={kind}
            onChange={(v) => { setKind(v as ConversationKind); setRecordId(""); }}
            options={KIND_OPTIONS}
          />
        )}
        {!preset &&
          (options.isPending ? (
            <Spinner />
          ) : noRecords ? (
            <p>{kind === "tenancy" ? "There is no current tenancy to message about." : "There is no property to message about."}</p>
          ) : (
            <SelectField
              label={kind === "tenancy" ? "Tenancy" : "Property"}
              name="record"
              value={chosen}
              onChange={setRecordId}
              options={options.data ?? []}
              error={errors.tenancy_id ?? errors.property_id}
            />
          ))}
        <p className="text-xs text-body">
          {kind === "tenancy"
            ? "The tenants of this tenancy and the people who manage it can read this conversation."
            : "The landlords of this property and the people who manage it can read this conversation."}
        </p>
        <TextField label="Subject" name="subject" value={subject} onChange={setSubject} maxLength={MAX_SUBJECT} error={errors.subject} required />
        <TextArea label="Message" name="body" value={body} onChange={setBody} maxLength={MAX_BODY} error={errors.body} required />
        <FormError error={create.error} fallback="Could not start the conversation" />
      </form>
    </Dialog>
  );
}
