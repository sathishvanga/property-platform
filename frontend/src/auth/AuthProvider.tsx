import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, type ReactNode } from "react";
import { api, setCsrfToken, type Me, type Membership } from "@/api/client";
import { unwrap } from "@/api/errors";

type AuthApi = {
  me: Me | null;
  loading: boolean;
  error: boolean;
  retry: () => void;
  refresh: () => Promise<void>;
  /** Switch role or agency. Drops every cached query except "me" so the old view never shows. */
  switchMembership: (membershipId: string) => Promise<void>;
  /** End the session and forget all cached data. Resolves to the identity provider's logout URL. */
  logout: () => Promise<string>;
  activeMembership: Membership | null;
  role: string | null;
  can: (permission: string) => boolean;
  /** True when the user holds any of the permissions (for example `properties.manage` or its `_own` variant). */
  canAny: (...permissions: string[]) => boolean;
  /** A platform operator (held through the platform, never through a membership). */
  isOperator: boolean;
  canOperate: (permission: string) => boolean;
};

const AuthContext = createContext<AuthApi | null>(null);
export const ME_KEY = ["me"] as const;

async function fetchMe(): Promise<Me | null> {
  const result = await api.GET("/api/v1/auth/me");
  if (result.response.status === 401) {
    setCsrfToken(null);
    return null;
  }
  const me = unwrap(result);
  // Set the token before any screen renders: child effects run before this provider's effect,
  // so a screen that writes on mount would otherwise send no token.
  setCsrfToken(me.csrf_token);
  return me;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  // Who the person is, what is open and what waits for them (a suspension, an approval, an invite)
  // can change while the tab is open, so this one query is read again when the person comes back
  // to the window: at most once a minute, because of the stale time (spec D66).
  const query = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, retry: false, refetchOnWindowFocus: true });
  const me = query.data ?? null;
  const refetch = query.refetch;

  useEffect(() => setCsrfToken(me?.csrf_token ?? null), [me?.csrf_token]);

  // The person's own settings and recent emails are kept under the same first word as `me`, so
  // they outlive the clearing done when a workspace is left. They go here, once the page that
  // showed them has gone: any earlier and it would ask for them again and be refused.
  const open = me?.active_membership_id;
  useEffect(() => {
    queryClient.removeQueries({ type: "inactive", predicate: (q) => q.queryKey[0] === ME_KEY[0] && q.queryKey.length > 1 });
  }, [open, queryClient]);

  const value = useMemo<AuthApi>(() => {
    const activeMembership = me?.memberships.find((m) => m.id === me.active_membership_id) ?? null;
    return {
      me,
      loading: query.isPending,
      error: query.isError,
      retry: () => void refetch(),
      // Exact: the notification settings' keys start with the same word and are not about access.
      refresh: () => queryClient.invalidateQueries({ queryKey: ME_KEY, exact: true }),
      switchMembership: async (membershipId) => {
        unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: membershipId } }));
        queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
        await queryClient.invalidateQueries({ queryKey: ME_KEY });
      },
      logout: async () => {
        const { logout_url } = unwrap(await api.POST("/api/v1/auth/logout"));
        queryClient.clear();
        return logout_url;
      },
      activeMembership,
      role: activeMembership?.role ?? null,
      can: (permission) => me?.permissions.includes(permission) ?? false,
      canAny: (...permissions) => permissions.some((p) => me?.permissions.includes(p) ?? false),
      isOperator: (me?.operator_permissions.length ?? 0) > 0,
      canOperate: (permission) => me?.operator_permissions.includes(permission) ?? false,
    };
  }, [me, query.isPending, query.isError, refetch, queryClient]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthApi {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
