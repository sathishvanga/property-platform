import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Me } from "@/api/client";
import { ApiError, fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { ME_KEY, useAuth } from "@/auth/AuthProvider";
import { ownWorkspaceMembership } from "@/auth/workspace";
import { useSendOnce } from "@/lib/useSendOnce";
import { BackLink, Button, Card, EmptyState, FormError, TextField, useFocusFirstError } from "@/ui";

export const DEFAULT_WORKSPACE_NAME = "My properties";
export const DEFAULT_PUBLIC_LABEL = "Private landlord";

/** Said before the name is chosen, not found out on Home afterwards (spec D9, D86). */
const LABEL_HINT = "Applicants see this instead of your name. Private landlord can be used straight away. We look at any other name, such as a business name, before your adverts are shown.";

type Values = { name: string; public_label: string };

export function validateWorkspace(v: Values): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.name.trim()) errors.name = "Enter a workspace name";
  else if (v.name.trim().length > 120) errors.name = "Use 120 characters or fewer";
  if (!v.public_label.trim()) errors.public_label = "Enter the name shown on listings";
  else if (v.public_label.trim().length > 80) errors.public_label = "Use 80 characters or fewer";
  return errors;
}

function isWorkspaceExists(error: unknown): boolean {
  return error instanceof ApiError && error.problem.status === 409 && error.problem.type === "workspace-exists";
}

export function StartWorkspace() {
  const { me, switchMembership } = useAuth();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const sendOnce = useSendOnce();
  const formRef = useRef<HTMLFormElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [values, setValues] = useState<Values>({ name: DEFAULT_WORKSPACE_NAME, public_label: DEFAULT_PUBLIC_LABEL });
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  useEffect(() => heading.current?.focus(), []);

  const open = useMutation({
    mutationFn: switchMembership,
    onSuccess: () => navigate("/home", { replace: true }),
  });

  const create = useMutation({
    mutationFn: async () => {
      let membershipId: string;
      try {
        const body = { name: values.name.trim(), public_label: values.public_label.trim() };
        membershipId = unwrap(await api.POST("/api/v1/workspaces", { body })).membership_id;
      } catch (error) {
        if (!isWorkspaceExists(error)) throw error;
        // Created earlier (another tab, or a retry after a lost response): open that one instead.
        await queryClient.invalidateQueries({ queryKey: ME_KEY });
        const existing = ownWorkspaceMembership(queryClient.getQueryData<Me | null>(ME_KEY) ?? null);
        if (!existing) throw error;
        membershipId = existing.id;
      }
      await switchMembership(membershipId);
    },
    onSuccess: () => navigate("/home", { replace: true }),
  });

  useEffect(() => {
    if (create.error) setAttempt((a) => a + 1);
  }, [create.error]);

  const existing = ownWorkspaceMembership(me);
  const errors: FieldErrors = { ...fieldErrors(create.error), ...clientErrors };
  const set = (key: keyof Values) => (v: string) => setValues((prev) => ({ ...prev, [key]: v }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (create.isPending) return;
    const found = validateWorkspace(values);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    sendOnce(create);
  };

  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      <div className="flex items-center gap-3">
        <BackLink to="/" />
        <h1 ref={heading} tabIndex={-1} className="min-w-0 flex-1 text-2xl font-bold text-navy outline-none">Start managing your properties</h1>
      </div>
      {existing && !create.isPending ? (
        <EmptyState
          title="You already manage your own properties"
          text="Open your properties to carry on where you left off."
          action={
            <Button loading={open.isPending} onClick={() => sendOnce(open, existing.id)}>
              Open your properties
            </Button>
          }
        />
      ) : (
        <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
          <p className="text-sm text-body">
            Add your properties, publish listings and choose your tenants yourself. You can still use any other access you have.
          </p>
          <Card>
            <div className="space-y-3">
              <TextField
                label="Workspace name"
                name="name"
                value={values.name}
                onChange={set("name")}
                error={errors.name}
                maxLength={120}
                hint="For you and people you add as co-owners. Listings, applicants and tenants see the name shown on listings."
                required
              />
              <TextField
                label="Name shown on listings"
                name="public_label"
                value={values.public_label}
                onChange={set("public_label")}
                error={errors.public_label}
                maxLength={80}
                hint={LABEL_HINT}
                required
              />
            </div>
          </Card>
          <FormError error={create.error} fallback="Could not create your workspace. Please try again." />
          <Button type="submit" className="w-full" loading={create.isPending}>
            Create workspace
          </Button>
        </form>
      )}
    </div>
  );
}
