import { useRef } from "react";

type Sendable<V> = { mutateAsync: (variables: V) => Promise<unknown> };

/** Sends a mutation once however fast the button is clicked: a ref, because state is not updated
 * until the next render. It opens again when the request settles. It waits on the request's own
 * promise, so it opens again even when the mutation was reset while the request was on its way
 * (a callback given to `mutate` is dropped by a reset, and the guard would then stay shut). A
 * mutation that takes variables (a row's id) is given them as the second argument. */
export function useSendOnce() {
  const sending = useRef(false);
  // [V] in brackets: variables that are one of several shapes are still one argument.
  return function sendOnce<V = void>(mutation: Sendable<V>, ...variables: [V] extends [void] ? [] : [V]): void {
    if (sending.current) return;
    sending.current = true;
    const reopen = () => {
      sending.current = false;
    };
    // A refusal is shown by the screen from the mutation's own state: here it only reopens the guard.
    mutation.mutateAsync(variables[0] as V).then(reopen, reopen);
  };
}
