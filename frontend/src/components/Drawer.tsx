import { useEffect, type ReactNode } from "react";
import { XIcon } from "./Icons";

interface Props {
  open: boolean;
  side: "left" | "right";
  title: string;
  label: string;
  onClose: () => void;
  header?: ReactNode;
  children: ReactNode;
}

/** Side panel: docked beside the mic on wide screens, an overlay sheet on phones. Escape closes it. */
export function Drawer({ open, side, title, label, onClose, header, children }: Props) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  const edge = side === "right" ? "right-0 border-l" : "left-0 border-r";
  return (
    <>
      <div className="fixed inset-0 z-30 bg-ink/30 lg:hidden" onClick={onClose} aria-hidden="true" />
      <aside
        className={`fixed inset-y-0 ${edge} z-40 flex w-full max-w-sm flex-col border-line bg-bg animate-rise lg:sticky lg:top-0 lg:z-auto lg:h-screen ${
          side === "right" ? "lg:w-[380px]" : "lg:w-[300px]"
        } lg:max-w-none lg:shrink-0`}
        aria-label={label}
      >
        <div className="flex items-center justify-between px-4 pb-2 pt-3">
          <div className="font-bold">{title}</div>
          <button className="grid h-8 w-8 place-items-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink" onClick={onClose} aria-label={`Close ${title}`}>
            <XIcon />
          </button>
        </div>
        {header}
        <div className="flex-1 overflow-y-auto p-4">{children}</div>
      </aside>
    </>
  );
}
