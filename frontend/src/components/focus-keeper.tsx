"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

const PLACES = "section, article, aside, form, li, dialog[open], main";

function ancestorsOf(element: Element): Element[] {
  const path: Element[] = [];
  for (let at: Element | null = element; at !== null; at = at.parentElement) path.push(at);
  return path;
}

function moveTo(element: HTMLElement): void {
  if (element.tabIndex < 0) element.tabIndex = -1;
  element.focus({ preventScroll: element.tagName === "MAIN" });
}

/**
 * Keeps people who use the keyboard or a screen reader at their place.
 *
 * Without it, the browser starts again at the top of the page when another page opens, or when the
 * button that was pressed disappears together with its part of the page.
 */
export function FocusKeeper() {
  const pathname = usePathname();
  const last = useRef(pathname);

  useEffect(() => {
    if (last.current === pathname) return;
    last.current = pathname;
    const content = document.getElementById("content");
    if (content !== null) moveTo(content);
  }, [pathname]);

  useEffect(() => {
    let path: Element[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;

    const remember = ({ target }: FocusEvent) => {
      path = target instanceof Element ? ancestorsOf(target) : [];
    };
    const check = () => {
      const [lost, ...around] = path;
      if (lost === undefined || document.activeElement !== document.body) return;
      // Still there: the person has left it by clicking somewhere else.
      if (lost.isConnected && !lost.matches(":disabled")) return;
      const place = around.find(
        (element) =>
          element.isConnected && element.matches(PLACES) && !element.closest("dialog:not([open])"),
      );
      path = [];
      const target = place?.querySelector("h1, h2, h3") ?? place;
      if (target instanceof HTMLElement) moveTo(target);
    };
    const observer = new MutationObserver(() => {
      // A moment later, because a dialog that closes gives the focus back by itself.
      clearTimeout(timer);
      timer = setTimeout(check, 50);
    });

    document.addEventListener("focusin", remember);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["disabled"],
    });
    return () => {
      document.removeEventListener("focusin", remember);
      observer.disconnect();
      clearTimeout(timer);
    };
  }, []);
  return null;
}
