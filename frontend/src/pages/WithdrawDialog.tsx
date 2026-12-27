import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { Button, Dialog, useToast } from "@/ui";

export function WithdrawDialog({ applicationId, onClose }: { applicationId: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const withdraw = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/applications/{application_id}/withdraw", { params: { path: { application_id: applicationId } } })),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["applications"] }),
        queryClient.invalidateQueries({ queryKey: ["application", applicationId] }),
      ]);
      toast.show("Application withdrawn");
    },
    onError: (e) => toast.show(errorText(e, "Could not withdraw the application"), "error"),
    onSettled: onClose,
  });
  return (
    <Dialog
      open
      title="Withdraw this application?"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="destructive" loading={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw</Button>
        </>
      }
    >
      The agency will stop considering it. You can apply again while the listing is open.
    </Dialog>
  );
}
