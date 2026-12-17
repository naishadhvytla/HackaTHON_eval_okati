"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useSyncExternalStore } from "react";

import { announce } from "@/lib/announce";

const TEXT = "The connection is interrupted. What you see may be out of date.";

/** A page keeps what it has when it cannot be refreshed, but it has to say so. */
export function Connection() {
  const cache = useQueryClient().getQueryCache();
  const isInterrupted = useSyncExternalStore(
    useCallback((tell) => cache.subscribe(tell), [cache]),
    () =>
      cache
        .getAll()
        .some((query) => query.isActive() && query.state.status === "error" && query.state.data !== undefined),
    () => false,
  );
  useEffect(() => {
    if (isInterrupted) announce(TEXT);
  }, [isInterrupted]);
  if (!isInterrupted) return null;
  return <p className="mb-6 rounded-md bg-alert-field p-4 font-semibold">{TEXT}</p>;
}
