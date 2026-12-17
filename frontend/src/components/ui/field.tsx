"use client";

import { useEffect, useId, type ComponentProps, type ReactNode } from "react";

const BOX =
  "w-full rounded-md border-2 border-line bg-white px-3 py-2 text-ink " +
  "placeholder:text-quiet aria-invalid:border-alert disabled:bg-field";

interface Frame {
  label: string;
  hint?: ReactNode;
  error?: string | undefined;
}

/** The label, the hint and the error belong to the input for screen readers as well. */
function Framed({
  label,
  hint,
  error,
  children,
}: Frame & { children: (ids: Record<string, string | boolean | undefined>) => ReactNode }) {
  const id = useId();
  useEffect(() => {
    if (error === undefined) return;
    // After a refusal one is at the first field that needs a change, and hears what is wrong.
    const field = document.getElementById(id);
    const first = field?.closest("form, section")?.querySelector("[aria-invalid=true]");
    if (first === field) field?.focus();
  }, [error, id]);
  const described = [hint ? `${id}-hint` : "", error ? `${id}-error` : ""].join(" ").trim();
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="font-semibold">
        {label}
      </label>
      {hint !== undefined && (
        <p id={`${id}-hint`} className="text-sm text-quiet">
          {hint}
        </p>
      )}
      {children({
        id,
        "aria-invalid": error === undefined ? undefined : true,
        "aria-describedby": described === "" ? undefined : described,
      })}
      {error !== undefined && (
        <p id={`${id}-error`} className="text-sm font-semibold text-alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function Field({ label, hint, error, className, ...rest }: Frame & ComponentProps<"input">) {
  return (
    <Framed label={label} hint={hint} error={error}>
      {(ids) => <input {...rest} {...ids} className={`${BOX} min-h-11 ${className ?? ""}`} />}
    </Framed>
  );
}

export function TextField({ label, hint, error, ...rest }: Frame & ComponentProps<"textarea">) {
  return (
    <Framed label={label} hint={hint} error={error}>
      {(ids) => <textarea rows={5} {...rest} {...ids} className={BOX} />}
    </Framed>
  );
}

export function Choice({ label, hint, error, ...rest }: Frame & ComponentProps<"select">) {
  return (
    <Framed label={label} hint={hint} error={error}>
      {(ids) => <select {...rest} {...ids} className={`${BOX} min-h-11`} />}
    </Framed>
  );
}
