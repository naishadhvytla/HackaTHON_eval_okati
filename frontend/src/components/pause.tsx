import { Button } from "./ui/button";

interface PauseProps {
  isPaused: boolean;
  onChange: (isPaused: boolean) => void;
}

/** What changes by itself can be stopped (WCAG 2.2.2). */
export function Pause({ isPaused, onChange }: PauseProps) {
  return (
    <Button look="text" onClick={() => onChange(!isPaused)}>
      {isPaused ? "Go on refreshing this page" : "Stop refreshing this page"}
    </Button>
  );
}
