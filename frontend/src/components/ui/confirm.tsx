"use client";

import { useState, type ReactNode } from "react";

import { Button } from "./button";
import { Dialog } from "./dialog";
import { Problem } from "./notice";

interface ConfirmProps {
  /** What the button says. The dialog's button says the same. */
  action: string;
  /** Goes on with the name for screen readers, if the same button is there more than once. */
  about?: string;
  busy: string;
  title: string;
  look?: "main" | "plain" | "danger";
  disabled?: boolean;
  /** What happens, and whether it can be undone. */
  children: ReactNode;
  onConfirm: () => Promise<unknown>;
}

/** A button for something that cannot be undone. It stays open and says why if it fails. */
export function Confirm(props: ConfirmProps) {
  const { action, about, busy, title, look = "main", disabled = false, children, onConfirm } = props;
  const [isOpen, setIsOpen] = useState(false);
  const [isWorking, setIsWorking] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function run() {
    setIsWorking(true);
    setError(null);
    try {
      await onConfirm();
      setIsOpen(false);
    } catch (problem) {
      setError(problem);
    } finally {
      setIsWorking(false);
    }
  }

  function open() {
    setError(null);
    setIsOpen(true);
  }

  return (
    <>
      {/* Only the second press destroys something, so only that button is red. */}
      <Button look={look === "danger" ? "plain" : look} disabled={disabled} onClick={open}>
        {action}
        {about !== undefined && (
          <>
            {" "}
            <span className="sr-only">{about}</span>
          </>
        )}
      </Button>
      <Dialog title={title} isOpen={isOpen} isLocked={isWorking} onClose={() => setIsOpen(false)}>
        <div className="flex flex-col gap-4">
          {children}
          <Problem error={error} />
          <div className="flex flex-wrap gap-3">
            <Button look={look === "plain" ? "main" : look} busy={isWorking && busy} onClick={run}>
              {action}
            </Button>
            <Button look="plain" disabled={isWorking} onClick={() => setIsOpen(false)}>
              Cancel
            </Button>
          </div>
        </div>
      </Dialog>
    </>
  );
}
