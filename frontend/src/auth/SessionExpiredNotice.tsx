import { useEffect, useState } from "react";
import { SESSION_EXPIRED_EVENT } from "@/api/client";
import { Button, Dialog } from "@/ui";
import { loginRedirect } from "./loginRedirect";

export function SessionExpiredNotice() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onExpired = () => setOpen(true);
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, []);
  return (
    <Dialog
      open={open}
      title="Your session has expired"
      onClose={() => setOpen(false)}
      actions={<Button onClick={() => loginRedirect.go()}>Log in again</Button>}
    >
      For your security you were signed out after a period of inactivity.
    </Dialog>
  );
}
