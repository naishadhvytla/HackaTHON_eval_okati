"use client";

import { useState } from "react";

interface Work {
  isWorking: boolean;
  error: unknown;
  /** Runs it and keeps the error, if there is one. Returns whether it worked. */
  run: (work: () => Promise<unknown>) => Promise<boolean>;
}

export function useWork(): Work {
  const [isWorking, setIsWorking] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return {
    isWorking,
    error,
    run: async (work) => {
      setIsWorking(true);
      setError(null);
      try {
        await work();
        return true;
      } catch (problem) {
        setError(problem);
        return false;
      } finally {
        setIsWorking(false);
      }
    },
  };
}
