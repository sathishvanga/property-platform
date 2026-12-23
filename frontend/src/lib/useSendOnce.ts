import { useRef } from "react";

type Sendable<V> = { mutate: (variables: V, options?: { onSettled?: () => void }) => void };

/** Sends a mutation once however fast the button is clicked: a ref, because state is not updated
 * until the next render. It opens again when the request settles. A mutation that takes
 * variables (a row's id) is given them as the second argument. */
export function useSendOnce() {
  const sending = useRef(false);
  // [V] in brackets: variables that are one of several shapes are still one argument.
  return function sendOnce<V = void>(mutation: Sendable<V>, ...variables: [V] extends [void] ? [] : [V]): void {
    if (sending.current) return;
    sending.current = true;
    mutation.mutate(variables[0] as V, { onSettled: () => (sending.current = false) });
  };
}
