import type { ReactNode } from "react";
import { Drawer } from "./Drawer";

export type SidebarTab = "overview" | "records" | "alerts" | "demo" | "scan"; // scan: opened by the scan button, no tab

interface Props {
  open: boolean;
  tab: SidebarTab;
  unread: number;
  onTab: (tab: SidebarTab) => void;
  onClose: () => void;
  children: ReactNode;
}

/** Business details on demand (right side). The voice session keeps running while it is open. */
export function Sidebar({ open, tab, unread, onTab, onClose, children }: Props) {
  const tabs: [SidebarTab, string][] = [["overview", "Overview"], ["records", "Records"], ["alerts", unread ? `Alerts · ${unread}` : "Alerts"], ["demo", "Demo"]];
  return (
    <Drawer
      open={open}
      side="right"
      title="Business"
      label="Business details"
      onClose={onClose}
      header={
        <div className="mx-4 grid grid-cols-4 rounded-xl bg-surface-2 p-1" role="tablist">
          {tabs.map(([key, text]) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => onTab(key)}
              className={`rounded-lg py-1.5 text-xs font-semibold ${tab === key ? "bg-surface text-ink shadow-sm" : "text-muted"}`}>
              {text}
            </button>
          ))}
        </div>
      }
    >
      {children}
    </Drawer>
  );
}
