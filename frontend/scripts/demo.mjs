// The website for the demo system of backend/e2e/stack.py:  npm run demo
// With "build" as an argument it builds and starts the production version, for the browser tests.
import { spawnSync } from "node:child_process";

const env = {
  ...process.env,
  NEXT_PUBLIC_API_BASE_URL: process.env.DEMO_API ?? "http://localhost:8000",
  NEXT_PUBLIC_SUPABASE_URL: process.env.DEMO_AUTH ?? "http://127.0.0.1:54321",
  NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "sb_publishable_demo",
};
const next = "node_modules/next/dist/bin/next";
const port = process.env.DEMO_PORT ?? "3000";

function run(...args) {
  const { status } = spawnSync(process.execPath, [next, ...args], { env, stdio: "inherit" });
  if (status !== 0) process.exit(status ?? 1);
}

if (process.argv[2] === "build") {
  run("build");
  run("start", "--port", port);
} else {
  run("dev", "--port", port);
}
