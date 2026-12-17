import { AuthError } from "@supabase/auth-js";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { serve, requests } from "../../../tests/fake-api";
import { refusal, renderPage } from "../../../tests/person";

import { ForgotPasswordForm } from "./forgot-password/forgot-password-form";
import { NewPasswordForm } from "./new-password/new-password-form";
import { RegisterForm } from "./register/register-form";
import { SignInForm } from "./sign-in/sign-in-form";
import { Welcome } from "./welcome/welcome";

const { router, service, session } = vi.hoisted(() => ({
  router: { replace: vi.fn() },
  service: {
    signUp: vi.fn(),
    signInWithPassword: vi.fn(),
    resetPasswordForEmail: vi.fn(),
    updateUser: vi.fn(),
  },
  session: { userId: null as string | null | undefined },
}));
vi.mock("@/api/client", async () => (await import("../../../tests/fake-api")).client);
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/auth/client", () => ({ auth: () => service }));
vi.mock("@/auth/session", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const { unwrap } = await import("@/api/problem");
  const { client } = await import("../../../tests/fake-api");
  return {
    useUserId: () => session.userId,
    useAccount: () =>
      useQuery({
        queryKey: ["account"],
        queryFn: () => unwrap(client.api.GET("/account") as never),
        enabled: typeof session.userId === "string",
      }),
  };
});

const refused = (code: string) => ({ error: new AuthError("x", 400, code) });

beforeEach(() => {
  vi.clearAllMocks();
  session.userId = null;
});

describe("creating an account", () => {
  // Otherwise anybody could find out who has an account here.
  test.each([
    ["a new address", { error: null }],
    ["an address that has an account", refused("user_already_exists")],
  ])("the page answers the same for %s", async (_, result) => {
    const user = userEvent.setup();
    service.signUp.mockResolvedValue(result);
    renderPage(<RegisterForm />);
    await user.type(screen.getByLabelText("Email address"), "asha@demo.test");
    await user.type(screen.getByLabelText("Password"), "long enough");
    await user.click(screen.getByRole("button", { name: "Create an account" }));
    expect(await screen.findByRole("heading", { name: "Check your email" })).toBeDefined();
    expect(service.signUp.mock.calls[0]?.[0].options.emailRedirectTo).toMatch(/\/welcome$/);
  });

  test("a password that is too weak is refused in plain words", async () => {
    const user = userEvent.setup();
    service.signUp.mockResolvedValue(refused("weak_password"));
    renderPage(<RegisterForm />);
    await user.type(screen.getByLabelText("Email address"), "asha@demo.test");
    await user.type(screen.getByLabelText("Password"), "12345678");
    await user.click(screen.getByRole("button", { name: "Create an account" }));
    expect((await screen.findByRole("alert")).textContent).toContain("at least 8 characters");
  });
});

describe("signing in", () => {
  test("opens the first page, also if the log could not be told", async () => {
    const user = userEvent.setup();
    serve({ "POST /account/sign-in": refusal("NOT_REGISTERED", "x", 403) });
    service.signInWithPassword.mockResolvedValue({ error: null });
    renderPage(<SignInForm />);
    await user.type(screen.getByLabelText("Email address"), "asha@demo.test");
    await user.type(screen.getByLabelText("Password"), "right");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/home"));
    expect(requests("POST /account/sign-in")).toHaveLength(1);
  });

  test("a wrong password says nothing about which part was wrong", async () => {
    const user = userEvent.setup();
    service.signInWithPassword.mockResolvedValue(refused("invalid_credentials"));
    renderPage(<SignInForm />);
    await user.type(screen.getByLabelText("Email address"), "asha@demo.test");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("The email address or the password is wrong.");
    expect(router.replace).not.toHaveBeenCalled();
    const button = screen.getByRole("button", { name: "Sign in" });
    expect(document.activeElement).toBe(button);
  });
});

describe("a forgotten password", () => {
  test("the answer does not say whether the address is known", async () => {
    const user = userEvent.setup();
    service.resetPasswordForEmail.mockResolvedValue({ error: null });
    renderPage(<ForgotPasswordForm />);
    await user.type(screen.getByLabelText("Email address of your account"), "x@demo.test");
    await user.click(screen.getByRole("button", { name: "Send me a link" }));
    expect(await screen.findByText(/^If there is an account/)).toBeDefined();
  });

  test("the new password is saved only with a link that works", async () => {
    const user = userEvent.setup();
    const { unmount } = renderPage(<NewPasswordForm />);
    expect(screen.getByText("This link does not work any more")).toBeDefined();
    unmount();
    session.userId = "u-1";
    service.updateUser.mockResolvedValueOnce(refused("same_password")).mockResolvedValue({ error: null });
    renderPage(<NewPasswordForm />);
    await user.type(screen.getByLabelText("New password"), "another one");
    await user.click(screen.getByRole("button", { name: "Save the new password" }));
    expect((await screen.findByRole("alert")).textContent).toContain("your present password");
    await user.click(screen.getByRole("button", { name: "Save the new password" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/home"));
  });
});

describe("the page behind the first email", () => {
  test("asks for a sign-in if the link was opened elsewhere", () => {
    renderPage(<Welcome />);
    expect(screen.getByText("Sign in to go on")).toBeDefined();
  });

  test("asks for the name only if there is no account yet", async () => {
    const user = userEvent.setup();
    session.userId = "u-1";
    serve({ "GET /account": refusal("NOT_REGISTERED", "x", 403), "POST /account": {} });
    renderPage(<Welcome />);
    expect(screen.queryByText("Who are you?")).toBeNull();
    await user.type(await screen.findByLabelText("Your full name"), "Asha Rao");
    await user.click(screen.getByRole("button", { name: "Finish my registration" }));
    await waitFor(() => expect(requests("POST /account")).toHaveLength(1));
    expect(requests("POST /account")[0]?.body).toEqual({ display_name: "Asha Rao", college: "" });
  });

  test("goes on if the account exists, and shows an outage as an outage", async () => {
    session.userId = "u-1";
    serve({ "GET /account": { id: "u-1" } });
    const { unmount } = renderPage(<Welcome />);
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/home"));
    unmount();
    serve({ "GET /account": refusal("UNAVAILABLE", "Not available at the moment.", 503) });
    renderPage(<Welcome />);
    expect((await screen.findByRole("alert")).textContent).toContain("Not available");
    expect(screen.queryByText("Who are you?")).toBeNull();
  });
});
