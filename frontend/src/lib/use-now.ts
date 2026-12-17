"use client";

import { useEffect, useState } from "react";

const TICK = 15_000;

/** The time, which goes on while the page is open. A deadline may pass meanwhile. */
export function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), TICK);
    return () => clearInterval(timer);
  }, []);
  return now;
}
