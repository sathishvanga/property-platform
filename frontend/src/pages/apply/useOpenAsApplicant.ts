import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useToast } from "@/ui";

/** From the apply page into the applicant's screens: switches to the applicant role (the one for
 * this advertiser when there is one) and opens `path`. */
export function useOpenAsApplicant(agencyName: string, path: string, failed: string) {
  const { me, switchMembership } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  return useMutation({
    mutationFn: async () => {
      const memberships = me?.memberships ?? [];
      const target =
        memberships.find((m) => m.role === "applicant" && m.agency_name === agencyName) ??
        memberships.find((m) => m.role === "applicant");
      if (target && me?.active_membership_id !== target.id) {
        await switchMembership(target.id);
      }
    },
    onSuccess: () => navigate(path),
    onError: (e) => toast.show(errorText(e, failed), "error"),
  });
}
