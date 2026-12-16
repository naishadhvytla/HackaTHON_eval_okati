/** What a page may load and whom it may talk to (SEC-06, SEC-08). */

interface Options {
  /** A new random number for every request. Only scripts that carry it may run. */
  nonce: string;
  /** Addresses of the API and of the sign-in service. */
  connectTo: readonly (string | undefined)[];
  isDevelopment: boolean;
}

export function contentSecurityPolicy({ nonce, connectTo, isDevelopment }: Options): string {
  const origins = connectTo.filter((address) => !!address).map((address) => new URL(address!).origin);
  const rules: Record<string, string[]> = {
    "default-src": ["'self'"],
    "script-src": ["'self'", `'nonce-${nonce}'`, "'strict-dynamic'"],
    "style-src": ["'self'"],
    "connect-src": ["'self'", ...origins],
    "img-src": ["'self'", "data:"],
    "font-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
  };
  if (isDevelopment) {
    // The development server reloads pages and shows its own messages this way.
    rules["script-src"]?.push("'unsafe-eval'");
    rules["style-src"]?.push("'unsafe-inline'");
    rules["connect-src"]?.push("ws:");
  }
  return Object.entries(rules)
    .map(([name, values]) => `${name} ${values.join(" ")};`)
    .join(" ")
    .slice(0, -1);
}
