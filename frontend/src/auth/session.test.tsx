import { useQuery } from "@tanstack/react-query";
import { act, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { renderPage } from "../../tests/person";

import { SessionProvider, useUserId } from "./session";

type Listener = (event: string, session: { user: { id: string } } | null) => void;
const { listen } = vi.hoisted(() => ({ listen: vi.fn() }));
vi.mock("./client", () => ({
  auth: () => ({
    onAuthStateChange: (listener: Listener) => {
      listen.mockImplementation(listener);
      return { data: { subscription: { unsubscribe: () => {} } } };
    },
  }),
}));
vi.mock("@/api/client", () => ({ api: {} }));

const load = vi.fn();

function Page() {
  const userId = useUserId();
  const { data } = useQuery({ queryKey: ["reviews"], queryFn: load, staleTime: Infinity });
  return (
    <p>
      {String(userId)} sees {data ?? "nothing"}
    </p>
  );
}

const tell = (event: string, id: string | null) =>
  act(async () => listen(event, id === null ? null : { user: { id } }));

beforeEach(() => {
  vi.clearAllMocks();
  load.mockResolvedValueOnce("the work of Asha").mockReturnValue(new Promise(() => {}));
});

describe("another person on the same computer", () => {
  test.each([
    ["signs in over the first one", async () => tell("SIGNED_IN", "ben")],
    [
      "signs in after the first one signed out",
      async () => {
        await tell("SIGNED_OUT", null);
        await tell("SIGNED_IN", "ben");
      },
    ],
  ])("%s, and sees nothing of the first", async (_, change) => {
    renderPage(
      <SessionProvider>
        <Page />
      </SessionProvider>,
    );
    await tell("INITIAL_SESSION", "asha");
    expect(await screen.findByText("asha sees the work of Asha")).toBeDefined();
    await change();
    expect(screen.getByText("ben sees nothing")).toBeDefined();
  });

  test("a new token of the same person changes nothing", async () => {
    renderPage(
      <SessionProvider>
        <Page />
      </SessionProvider>,
    );
    await tell("INITIAL_SESSION", "asha");
    await screen.findByText("asha sees the work of Asha");
    await tell("TOKEN_REFRESHED", "asha");
    expect(screen.getByText("asha sees the work of Asha")).toBeDefined();
  });
});
