import { AuthApiError } from "@supabase/auth-js";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { answer, refusal, renderPage } from "../../../../tests/person";

import { SignInForm } from "./sign-in-form";

const { post, replace, signInWithPassword } = vi.hoisted(() => ({
  post: vi.fn(),
  replace: vi.fn(),
  signInWithPassword: vi.fn(),
}));
vi.mock("@/api/client", () => ({ api: { POST: post } }));
vi.mock("@/auth/client", () => ({ auth: () => ({ signInWithPassword }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

async function signIn() {
  const user = userEvent.setup();
  renderPage(<SignInForm />);
  await user.type(screen.getByLabelText("Email address"), "asha@x.test");
  await user.type(screen.getByLabelText("Password"), "a-password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

beforeEach(() => vi.clearAllMocks());

describe("signing in", () => {
  test("is recorded and leads to the first page", async () => {
    signInWithPassword.mockResolvedValue({ error: null });
    post.mockResolvedValue(answer({}));
    await signIn();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/home"));
    expect(signInWithPassword).toHaveBeenCalledWith({ email: "asha@x.test", password: "a-password" });
    expect(post).toHaveBeenCalledWith("/account/sign-in");
  });

  test("a wrong password does not say which of the two is wrong", async () => {
    const error = new AuthApiError("Invalid login credentials", 400, "invalid_credentials");
    signInWithPassword.mockResolvedValue({ error });
    await signIn();
    expect((await screen.findByRole("alert")).textContent).toBe(
      "The email address or the password is wrong.",
    );
    expect(replace).not.toHaveBeenCalled();
  });

  test("text of the service that we do not know is not shown", async () => {
    signInWithPassword.mockResolvedValue({ error: new AuthApiError("internal xyz", 500, "odd") });
    await signIn();
    expect((await screen.findByRole("alert")).textContent).not.toContain("xyz");
  });

  test("without an account yet, the next page takes over", async () => {
    signInWithPassword.mockResolvedValue({ error: null });
    post.mockResolvedValue(refusal("NOT_REGISTERED", "Please complete your registration.", 403));
    await signIn();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/home"));
  });
});
