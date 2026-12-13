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
};

const AuthContext = createContext<AuthApi | null>(null);
export const ME_KEY = ["me"] as const;

async function fetchMe(): Promise<Me | null> {
  const result = await api.GET("/api/v1/auth/me");
  if (result.response.status === 401) return null;
  // Cast until S-F4 regenerates the schema with agency_kind on memberships.
  return unwrap(result) as Me;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, retry: false });
  const me = query.data ?? null;
  const refetch = query.refetch;

  useEffect(() => setCsrfToken(me?.csrf_token ?? null), [me?.csrf_token]);

  const value = useMemo<AuthApi>(() => {
    const activeMembership = me?.memberships.find((m) => m.id === me.active_membership_id) ?? null;
    return {
      me,
      loading: query.isPending,
      error: query.isError,
      retry: () => void refetch(),
      refresh: () => queryClient.invalidateQueries({ queryKey: ME_KEY }),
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
    };
  }, [me, query.isPending, query.isError, refetch, queryClient]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthApi {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
