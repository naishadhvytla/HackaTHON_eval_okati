"use client";

import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { api, type Schema } from "@/api/client";
import { unwrap } from "@/api/problem";

import { auth } from "./client";

export type Account = Schema["AccountView"];
export type Role = Schema["Role"];

/** ``undefined`` until the browser has looked, then the person's ID, or null if signed out. */
const SessionContext = createContext<string | null | undefined>(undefined);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [userId, setUserId] = useState<string | null | undefined>(undefined);
  const queries = useQueryClient();
  useEffect(() => {
    const { data } = auth().onAuthStateChange((event, session) => {
      setUserId(session?.user.id ?? null);
      // Nothing of one person may stay in the browser for the next one.
      if (event === "SIGNED_OUT") queries.clear();
    });
    return () => data.subscription.unsubscribe();
  }, [queries]);
  return <SessionContext value={userId}>{children}</SessionContext>;
}

export function useUserId(): string | null | undefined {
  return useContext(SessionContext);
}

/** The account with its roles. The server checks them again for everything. */
export function useAccount(): UseQueryResult<Account> {
  const userId = useUserId();
  return useQuery({
    queryKey: ["account", userId],
    queryFn: () => unwrap(api.GET("/account")),
    enabled: typeof userId === "string",
  });
}
