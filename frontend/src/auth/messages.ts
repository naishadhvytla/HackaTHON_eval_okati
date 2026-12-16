import { isAuthError } from "@supabase/auth-js";

const IN_PLAIN_WORDS: Record<string, string> = {
  invalid_credentials: "The email address or the password is wrong.",
  email_not_confirmed: "Confirm your email address first. The link is in the email we sent you.",
  weak_password: "Choose a password with at least 8 characters.",
  same_password: "This is your present password. Choose a new one.",
  over_email_send_rate_limit: "Too many emails were sent. Wait a few minutes and try again.",
  over_request_rate_limit: "Too many attempts. Wait a few minutes and try again.",
  user_already_exists: "There is already an account with this email address. Sign in instead.",
  email_address_invalid: "This email address is not valid.",
  otp_expired: "This link has been used already or is too old. Ask for a new one.",
  signup_disabled: "Registration is closed at the moment.",
};

/** What the sign-in service says, in words for the person. */
export function signInMessage(error: unknown): string {
  const code = isAuthError(error) ? error.code : undefined;
  return (
    IN_PLAIN_WORDS[code ?? ""] ?? "Signing in does not work at the moment. Try again in a minute."
  );
}
