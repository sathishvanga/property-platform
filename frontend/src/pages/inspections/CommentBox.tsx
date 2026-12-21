import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { Button, FormError, SelectField, TextArea } from "@/ui";
import { MAX_COMMENT } from "./labels";

const AUDIENCES = [
  { value: "landlords", label: "Landlords only" },
  { value: "everyone", label: "Landlords and tenants" },
];

/** A comment on the inspection or on one report version (spec D14): the managing side chooses the
 * audience, landlords' comments never reach tenants. On a version the tenants cannot see
 * (`tenantsSeeVersion` false) the comment is for landlords only, so it does not reveal it. */
export function CommentBox({
  inspectionId,
  level,
  version,
  label = "Add a comment",
  tenantsSeeVersion = true,
  onPosted,
}: {
  inspectionId: string;
  level: "manage" | "landlord" | "tenant";
  version?: number;
  label?: string;
  tenantsSeeVersion?: boolean;
  onPosted: () => Promise<void>;
}) {
  const [body, setBody] = useState("");
  const [audience, setAudience] = useState<"landlords" | "everyone">("landlords");
  const [problem, setProblem] = useState<string | undefined>();
  const [posted, setPosted] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const post = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/comments", {
          params: { path: { inspection_id: inspectionId } },
          body: { body, report_version: version ?? null, audience: tenantsSeeVersion ? audience : "landlords" },
        }),
      ),
    onSuccess: async () => {
      setBody("");
      setProblem(undefined);
      setPosted(true);
      box.current?.focus();
      await onPosted();
    },
  });
  const server = fieldErrors(post.error).body;
  return (
    <form
      noValidate
      className="space-y-3 rounded-card border border-line bg-white p-4"
      onSubmit={(e) => {
        e.preventDefault();
        const length = body.trim().length;
        if (length === 0 || length > MAX_COMMENT) setProblem("Enter a comment of up to 2,000 characters");
        else post.mutate();
      }}
    >
      <TextArea
        label={label}
        name="body"
        value={body}
        onChange={(v) => {
          setBody(v);
          setPosted(false);
        }}
        inputRef={box}
        maxLength={MAX_COMMENT}
        rows={3}
        required
        error={problem ?? server}
      />
      {level === "manage" && !tenantsSeeVersion && (
        <p className="text-xs text-body">
          Only landlords can see comments on this version until it is shared with the tenants
        </p>
      )}
      {level === "manage" && tenantsSeeVersion && (
        <SelectField label="Who can see it" name="audience" value={audience} onChange={(v) => setAudience(v as "landlords" | "everyone")} options={AUDIENCES} />
      )}
      {level === "landlord" && <p role="note" className="text-xs text-body">Tenants will not see your comments</p>}
      <FormError error={post.error && !server ? post.error : null} fallback="Could not post the comment" />
      <p role="status" className="sr-only">
        {posted ? "Comment posted" : ""}
      </p>
      <Button type="submit" loading={post.isPending}>
        Post comment
      </Button>
    </form>
  );
}
