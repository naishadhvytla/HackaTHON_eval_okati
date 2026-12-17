import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { refetch } from "../../tests/person";

import { Announcer } from "./announcer";
import { Shell } from "./shell";

const { signOut, me } = vi.hoisted(() => ({
  signOut: vi.fn(),
  me: { current: undefined as { display_name: string; roles: string[] } | undefined },
}));
vi.mock("@/auth/client", () => ({ auth: () => ({ signOut }) }));
vi.mock("@/auth/session", () => ({ useAccount: () => ({ data: me.current }) }));
vi.mock("next/navigation", () => ({ usePathname: () => "/organize/h-1" }));

let client: QueryClient;
const show = (content: React.ReactNode = null) =>
  render(
    <QueryClientProvider client={client}>
      <Shell>{content}</Shell>
      <Announcer />
    </QueryClientProvider>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  me.current = undefined;
});

describe("the frame of every page", () => {
  test("shows each person only what the roles allow, and where one is", () => {
    me.current = { display_name: "Olga", roles: ["STUDENT", "ORGANIZER"] };
    show();
    const menu = screen.getByRole("navigation", { name: "Sections" });
    expect([...menu.querySelectorAll("a")].map((link) => link.textContent)).toEqual([
      "Hackathons",
      "Organize",
    ]);
    const here = screen.getByRole("link", { name: "Organize" });
    expect(here.getAttribute("aria-current")).toBe("page");
  });

  test("has no menu for visitors, and signs out on demand", async () => {
    const { unmount } = show();
    expect(screen.queryByRole("navigation")).toBeNull();
    unmount();
    me.current = { display_name: "Olga", roles: ["STUDENT"] };
    show();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(signOut).toHaveBeenCalledTimes(1);
  });

  test("says that the connection is interrupted, until it is back", async () => {
    const text = "The connection is interrupted. What you see may be out of date.";
    const load = vi.fn().mockResolvedValue("marks");
    function Page() {
      const { data } = useQuery({ queryKey: ["x"], queryFn: load });
      return <p>{data}</p>;
    }
    show(<Page />);
    await screen.findByText("marks");
    expect(screen.queryByText(text)).toBeNull();
    load.mockRejectedValue(new TypeError("Failed to fetch"));
    await refetch(client);
    expect(screen.getAllByText(text)).toHaveLength(2); // to see and to hear
    expect(screen.getByText("marks")).toBeDefined();
    load.mockResolvedValue("marks");
    await refetch(client);
    expect(screen.getByRole("main").textContent).not.toContain(text);
  });
});
