"use client";

import Link from "next/link";
import { useEffect, type ComponentProps, type MouseEvent } from "react";

import { announce } from "@/lib/announce";

const LOOK = {
  main: "bg-ink px-5 text-white hover:bg-reading-a",
  plain: "border-2 border-line bg-white px-5 text-ink hover:bg-field",
  danger: "bg-alert px-5 text-white hover:bg-ink",
  text: "underline hover:text-reading-a",
} as const;

const BASE =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-md py-2 font-semibold " +
  "transition-colors disabled:cursor-not-allowed disabled:opacity-55 " +
  "aria-disabled:cursor-wait aria-disabled:opacity-55";

type Look = keyof typeof LOOK;

interface ButtonProps extends ComponentProps<"button"> {
  look?: Look;
  /** While it works, it cannot be pressed again, and says what it is doing. */
  busy?: string | false;
}

export function Button(props: ButtonProps) {
  const { look = "main", busy = false, children, className, onClick, ...rest } = props;
  const isBusy = busy !== false;

  useEffect(() => {
    if (busy !== false) announce(busy);
  }, [busy]);

  function press(event: MouseEvent<HTMLButtonElement>) {
    // Not "disabled", because a button that is disabled loses the focus of the keyboard.
    if (isBusy) event.preventDefault();
    else onClick?.(event);
  }

  return (
    <button
      type="button"
      {...rest}
      onClick={press}
      aria-disabled={isBusy || undefined}
      aria-busy={isBusy}
      className={`${BASE} ${LOOK[look]} ${className ?? ""}`}
    >
      {isBusy ? busy : children}
    </button>
  );
}

export function ButtonLink({
  look = "main",
  className,
  ...rest
}: ComponentProps<typeof Link> & { look?: Look }) {
  return <Link {...rest} className={`${BASE} ${LOOK[look]} ${className ?? ""}`} />;
}
