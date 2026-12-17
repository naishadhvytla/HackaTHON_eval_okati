/** Public settings. Next.js writes them into the browser's files, so no secret may be here. */

export const API_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
export const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
export const SUPABASE_KEY = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? "";
/** The key of the demo system in backend/e2e. No real project has it. */
export const IS_DEMO = SUPABASE_KEY === "sb_publishable_demo";
