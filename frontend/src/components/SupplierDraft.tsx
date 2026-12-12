import { useState } from "react";
import type { SupplierDraft } from "../lib/api";

/** A message Ceevaa drafted for the owner to send to a supplier. Ceevaa never contacts suppliers itself. */
export function SupplierDraftCard({ draft }: { draft: SupplierDraft }) {
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  if (dismissed === draft.text) return null;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(draft.text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <section className="card mt-3 p-3 animate-rise" aria-label={`Message for ${draft.supplier_name}`}>
      <div className="label mb-1.5">Message for {draft.supplier_name} · you send it</div>
      <p className="rounded-lg bg-surface-2 px-3 py-2 text-sm">{draft.text}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <a href={draft.whatsapp_url} target="_blank" rel="noreferrer"
           className="rounded-full bg-accent px-3 py-1 font-semibold text-white hover:opacity-90">
          Open in WhatsApp
        </a>
        <button onClick={copy} className="rounded-full border border-line px-3 py-1 hover:bg-surface-2">
          {copied ? "Copied" : "Copy"}
        </button>
        <button onClick={() => setDismissed(draft.text)} className="ml-auto text-xs text-muted hover:text-ink">
          Dismiss
        </button>
      </div>
      <p className="mt-1.5 text-[11px] text-muted">
        After the supplier confirms, tell Ceevaa the delivery time and it records and watches the order.
      </p>
    </section>
  );
}
