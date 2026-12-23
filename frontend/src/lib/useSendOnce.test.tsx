import { QueryClient, QueryClientProvider, useMutation } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSendOnce } from "./useSendOnce";

type Waiting = { finish: () => void; fail: () => void };
let waiting: Waiting[] = [];
let sent: string[] = [];

/** A send that stays on its way until the test lets it finish or fail. */
function Probe() {
  const sendOnce = useSendOnce();
  const save = useMutation({
    mutationFn: (what: string) => {
      sent.push(what);
      return new Promise<void>((resolve, reject) => waiting.push({ finish: resolve, fail: () => reject(new Error("refused")) }));
    },
  });
  return (
    <>
      <button onClick={() => sendOnce(save, `send ${sent.length + 1}`)}>Send</button>
      <button onClick={() => save.reset()}>Reset</button>
      <p>{save.status}</p>
    </>
  );
}

function renderProbe() {
  waiting = [];
  sent = [];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Probe />
    </QueryClientProvider>,
  );
}

const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const settle = (how: keyof Waiting) =>
  act(async () => {
    waiting.splice(0).forEach((w) => w[how]());
    await Promise.resolve();
  });

test("presses while a send is on its way are dropped, and the variables are passed", async () => {
  renderProbe();
  await press("Send");
  await press("Send");
  await press("Send");
  expect(sent).toEqual(["send 1"]);
  expect(screen.getByText("pending")).toBeInTheDocument();
});

test("it opens again when the send has finished", async () => {
  renderProbe();
  await press("Send");
  await settle("finish");
  expect(await screen.findByText("success")).toBeInTheDocument();
  await press("Send");
  expect(sent).toEqual(["send 1", "send 2"]);
});

test("it opens again when the send was refused, and the refusal stays on the mutation", async () => {
  renderProbe();
  await press("Send");
  await settle("fail");
  expect(await screen.findByText("error")).toBeInTheDocument();
  await press("Send");
  expect(sent).toHaveLength(2);
});

test("a reset while a send is on its way does not shut it for good", async () => {
  renderProbe();
  await press("Send");
  await press("Reset");
  expect(screen.getByText("idle")).toBeInTheDocument();
  // Still one request: the first has not finished, whatever the screen now shows.
  await press("Send");
  expect(sent).toHaveLength(1);
  await settle("finish");
  await press("Send");
  expect(sent).toHaveLength(2);
});
