import Link from "next/link";
import type { ComponentProps } from "react";

const LOOK = {
  main: "bg-ink text-white hover:bg-reading-a",
  plain: "bg-field text-ink hover:bg-field-strong",
  danger: "bg-alert text-white hover:bg-ink",
  text: "px-1 underline hover:text-reading-a",
} as const;

const BASE =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-5 py-2 font-semibold " +
  "transition-colors disabled:cursor-not-allowed disabled:opacity-55 aria-disabled:opacity-55";

type Look = keyof typeof LOOK;

interface ButtonProps extends ComponentProps<"button"> {
  look?: Look;
  /** While it works, it cannot be pressed again, and says what it is doing. */
  busy?: string | false;
}

export function Button({ look = "main", busy = false, children, className, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled === true || busy !== false}
      aria-busy={busy !== false}
      className={`${BASE} ${LOOK[look]} ${className ?? ""}`}
    >
      {busy === false ? children : busy}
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
