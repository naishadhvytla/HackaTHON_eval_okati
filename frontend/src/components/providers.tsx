"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { problemFrom } from "@/api/problem";
import { SessionProvider } from "@/auth/session";

import { Announcer } from "./announcer";
import { FocusKeeper } from "./focus-keeper";

const MOST_RETRIES = 2;

function makeClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        // A refusal stays a refusal. Only an outage is worth another try.
        retry: (count, error) =>
          count < MOST_RETRIES && ["UNREACHABLE", "UNAVAILABLE"].includes(problemFrom(error).code),
      },
      mutations: { retry: false },
    },
  });
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(makeClient);
  return (
    <QueryClientProvider client={client}>
      <SessionProvider>{children}</SessionProvider>
      <Announcer />
      <FocusKeeper />
    </QueryClientProvider>
  );
}
