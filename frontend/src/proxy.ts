import { NextResponse, type NextRequest } from "next/server";

import { API_URL, SUPABASE_URL } from "@/lib/config";
import { contentSecurityPolicy } from "@/lib/content-security";

/** Next.js reads the nonce from this header and puts it on its own scripts. */
export function proxy(request: NextRequest): NextResponse {
  const policy = contentSecurityPolicy({
    nonce: Buffer.from(crypto.randomUUID()).toString("base64"),
    connectTo: [API_URL, SUPABASE_URL],
    isDevelopment: process.env.NODE_ENV === "development",
  });
  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [{ source: "/((?!_next/static|_next/image|favicon.ico).*)" }],
};
