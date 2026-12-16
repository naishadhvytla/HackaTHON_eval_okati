import { AuthClient } from "@supabase/auth-js";

import { SUPABASE_KEY, SUPABASE_URL } from "@/lib/config";

type Auth = InstanceType<typeof AuthClient>;

let client: Auth | null = null;

/** Signing in at Supabase. This package cannot reach the database or the files. */
export function auth(): Auth {
  client ??= new AuthClient({
    url: `${SUPABASE_URL}/auth/v1`,
    headers: { apikey: SUPABASE_KEY },
    storageKey: "dual-lens-session",
    persistSession: true,
    autoRefreshToken: true,
    // The links in emails come back with a code that only this browser can use.
    detectSessionInUrl: true,
    flowType: "pkce",
  });
  return client;
}

/** A token that is still valid, or null if nobody is signed in. */
export async function accessToken(): Promise<string | null> {
  const { data } = await auth().getSession();
  return data.session?.access_token ?? null;
}
