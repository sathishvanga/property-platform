import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLeaveGuard } from "@/lib/useLeaveGuard";
import { Button } from "./Button";
import { Dialog } from "./Dialog";

/** Around a page's form: once something was typed or chosen, leaving the page asks first. `status`
 * is the form's own request: while it is on its way the page moves on by itself, and once it is
 * saved there is nothing left to lose until the next change. */
export function LeaveGuard({ status, children }: { status: "idle" | "pending" | "success" | "error"; children: ReactNode }) {
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (status === "success") setTouched(false);
  }, [status]);
  const guard = useLeaveGuard(touched && status !== "pending");
  // Only what is typed in this form counts, not a search box in a dialog drawn elsewhere.
  const box = useRef<HTMLDivElement>(null);
  return (
    <div
      ref={box}
      onChange={(e) => {
        if (box.current?.contains(e.target as Node)) setTouched(true);
      }}
    >
      {children}
      {guard.leaving && (
        <Dialog
          open
          title="Leave without saving?"
          onClose={guard.stay}
          actions={
            <>
              <Button variant="secondary" onClick={guard.stay}>Stay</Button>
              <Button onClick={guard.leave}>Leave</Button>
            </>
          }
        >
          What you have entered on this page has not been saved.
        </Dialog>
      )}
    </div>
  );
}
