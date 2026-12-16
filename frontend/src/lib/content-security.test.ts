import { describe, expect, test } from "vitest";

import { contentSecurityPolicy } from "./content-security";

const ORIGINS = ["https://api.example/v1", "https://project.supabase.example"];

describe("the content security policy", () => {
  test("allows only our own scripts with the number of this request", () => {
    const policy = contentSecurityPolicy({ nonce: "abc", connectTo: ORIGINS, isDevelopment: false });
    const scripts = policy.split("; ").find((part) => part.startsWith("script-src"));
    expect(scripts).toBe("script-src 'self' 'nonce-abc' 'strict-dynamic'");
    expect(policy).not.toContain("unsafe-eval");
    expect(policy).not.toContain("unsafe-inline");
  });

  test("lets the page talk to the API and the sign-in service and to nobody else", () => {
    const policy = contentSecurityPolicy({ nonce: "abc", connectTo: ORIGINS, isDevelopment: false });
    expect(policy).toContain(
      "connect-src 'self' https://api.example https://project.supabase.example;",
    );
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy).toContain("object-src 'none'");
    expect(policy).toContain("form-action 'self'");
  });

  test("leaves out an address that is not set", () => {
    const policy = contentSecurityPolicy({ nonce: "n", connectTo: [undefined, ""], isDevelopment: false });
    expect(policy).toContain("connect-src 'self';");
  });
});
