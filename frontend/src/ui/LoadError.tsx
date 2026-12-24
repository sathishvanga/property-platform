import { Link } from "react-router-dom";
import { errorText, isNotFound } from "@/api/errors";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";

/** `notFound` is for a page that knows its error means the thing does not exist. */
export function LoadError({ error, thing, notFound = false, onRetry }: { error: unknown; thing: string; notFound?: boolean; onRetry?: () => void }) {
  if (notFound || isNotFound(error)) {
    const title = `${thing.charAt(0).toUpperCase()}${thing.slice(1)} not found`;
    return (
      <EmptyState
        title={title}
        text="It may have been removed, or you may not have access to it."
        action={<Link className="text-sm font-semibold text-primary" to="/">Go to home</Link>}
      />
    );
  }
  return (
    <EmptyState
      title={`Couldn't load this ${thing}`}
      text={errorText(error, "Please try again.")}
      action={onRetry && <Button onClick={onRetry}>Retry</Button>}
    />
  );
}
