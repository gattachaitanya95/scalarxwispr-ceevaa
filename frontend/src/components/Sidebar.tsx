import { useEffect, type ReactNode } from "react";
import { XIcon } from "./Icons";

export type SidebarTab = "overview" | "alerts" | "demo";

interface Props {
  open: boolean;
  tab: SidebarTab;
  unread: number;
  onTab: (tab: SidebarTab) => void;
  onClose: () => void;
  children: ReactNode;
}

/**
 * Details on demand. Docked beside the mic on wide screens, an overlay sheet on phones.
 * The voice session keeps running while it is open.
 */
export function Sidebar({ open, tab, unread, onTab, onClose, children }: Props) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  const tabs: [SidebarTab, string][] = [["overview", "Overview"], ["alerts", unread ? `Alerts · ${unread}` : "Alerts"], ["demo", "Demo"]];

  return (
    <>
      <div className="fixed inset-0 z-30 bg-ink/30 lg:hidden" onClick={onClose} aria-hidden="true" />
      <aside
        className="fixed inset-y-0 right-0 z-40 flex w-full max-w-sm flex-col border-l border-line bg-bg animate-rise lg:sticky lg:top-0 lg:z-auto lg:h-screen lg:w-[380px] lg:max-w-none"
        aria-label="Business details"
      >
        <div className="flex items-center justify-between px-4 pb-2 pt-3">
          <div className="font-bold">Business</div>
          <button className="grid h-8 w-8 place-items-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink" onClick={onClose} aria-label="Close sidebar">
            <XIcon />
          </button>
        </div>
        <div className="mx-4 grid grid-cols-3 rounded-xl bg-surface-2 p-1" role="tablist">
          {tabs.map(([key, label]) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => onTab(key)}
              className={`rounded-lg py-1.5 text-xs font-semibold ${tab === key ? "bg-surface text-ink shadow-sm" : "text-muted"}`}>
              {label}
            </button>
          ))}
        </div>
        <div className="flex-1 overflow-y-auto p-4">{children}</div>
      </aside>
    </>
  );
}
