"use client";

import { useEffect, useState } from "react";

import { onAnnouncement } from "@/lib/announce";

/**
 * The one place that screen readers listen to. It is always there: many of them miss a text that
 * appears together with its frame.
 */
export function Announcer() {
  const [text, setText] = useState("");
  useEffect(
    // The same words twice would be no change, so nobody would hear them again.
    () => onAnnouncement((said) => setText((last) => (last === said ? `${said}\u00a0` : said))),
    [],
  );
  return (
    <p role="status" className="sr-only">
      {text}
    </p>
  );
}
