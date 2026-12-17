import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { answer, refetch, refusal, renderPage } from "../../tests/person";

import { Guard } from "./guard";

const { get, replace, session } = vi.hoisted(() => ({
  get: vi.fn(),
  replace: vi.fn(),
  session: { userId: "u-1" as string | null | undefined },
}));
vi.mock("@/api/client", () => ({ api: { GET: get } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));
vi.mock("./client", () => ({ auth: vi.fn() }));
vi.mock("./session", async (original) => ({
  ...(await original<typeof import("./session")>()),
  useUserId: () => session.userId,
  useAccount: () => {
    const { useQuery } = reactQuery;
    return useQuery({
      queryKey: ["account", session.userId],
      queryFn: () => unwrap(get("/account")),
      enabled: typeof session.userId === "string",
    });
  },
}));
const reactQuery = await import("@tanstack/react-query");
const { unwrap } = await import("@/api/problem");

const STUDENT = { id: "u-1", display_name: "Asha", email: "a@x", college: null, roles: ["STUDENT"] };

beforeEach(() => {
  vi.clearAllMocks();
  session.userId = "u-1";
});

describe("who may see a page", () => {
  test("someone with the role", async () => {
    get.mockResolvedValue(answer(STUDENT));
    renderPage(<Guard roles={["STUDENT", "JUDGE"]}>content</Guard>);
    expect(await screen.findByText("content")).toBeDefined();
    expect(replace).not.toHaveBeenCalled();
  });

  test("someone without the role is told what is missing", async () => {
    get.mockResolvedValue(answer(STUDENT));
    renderPage(<Guard roles={["JUDGE"]}>content</Guard>);
    expect(await screen.findByText("This page is not for your account")).toBeDefined();
    expect(screen.queryByText("content")).toBeNull();
  });

  test("nobody is sent away before the browser has looked for the session", () => {
    session.userId = undefined;
    renderPage(<Guard>content</Guard>);
    expect(screen.queryByText("content")).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });

  test("without a session, one signs in first", async () => {
    session.userId = null;
    renderPage(<Guard>content</Guard>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/sign-in"));
    expect(screen.queryByText("content")).toBeNull();
  });

  test("without an account, one finishes the registration first", async () => {
    get.mockResolvedValue(refusal("NOT_REGISTERED", "Please complete your registration.", 403));
    renderPage(<Guard>content</Guard>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/welcome"));
    expect(screen.queryByText("content")).toBeNull();
  });

  test("an outage is shown and never opens the page", async () => {
    get.mockResolvedValue(refusal("UNAVAILABLE", "This is not available at the moment.", 503));
    renderPage(<Guard>content</Guard>);
    expect((await screen.findByRole("alert")).textContent).toContain("not available");
    expect(screen.queryByText("content")).toBeNull();
  });

  test("a page stays open when the connection breaks for a moment", async () => {
    get.mockResolvedValueOnce(answer(STUDENT));
    const client = new reactQuery.QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <reactQuery.QueryClientProvider client={client}>
        <Guard>content</Guard>
      </reactQuery.QueryClientProvider>,
    );
    await screen.findByText("content");
    get.mockResolvedValue(refusal("UNAVAILABLE", "Not available.", 503));
    await refetch(client);
    expect(screen.getByText("content")).toBeDefined();
  });
});
