import { useEffect, useRef, useState } from "react";
import { api, type ScannedNote } from "../lib/api";

const LABELS: Record<string, string> = {
  customer_name: "Customer", product_description: "Product", quantity: "Quantity",
  fulfilment_day: "Day", fulfilment_time: "Time", unit_price: "Price (₹)", phone: "Phone", notes: "Notes",
};
const EDITABLE = ["customer_name", "product_description", "quantity", "fulfilment_day", "fulfilment_time"];
const WORKING = new Set(["uploaded", "processing"]);

/** Photos are shrunk to ~1600 px JPEG before upload (a 5 MB phone photo took 9 s to upload in the spike). */
export async function shrink(file: File, max = 1600): Promise<Blob> {
  if (!file.type.startsWith("image/") || typeof createImageBitmap !== "function") return file;
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, max / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, "image/jpeg", 0.85));
    return blob ?? file;
  } catch {
    return file;
  }
}

/** Which fields the owner must look at: missing, low confidence, unknown product, past date. */
export function flagged(note: ScannedNote): Record<string, string> {
  return Object.fromEntries(note.issues.map((i) => [i.field, i.reason]));
}

interface Props {
  /** A note finished extracting: key mode reads it back by voice. */
  onReady: (note: ScannedNote) => void;
  /** An order was added: refresh the screen. */
  onImported: () => void;
  /** Updated note pushed by the event stream (document.ready). */
  pushed?: ScannedNote | null;
  /** The note is settled (added or rejected, on screen or by voice): the panel can close. */
  onDone?: () => void;
}

const SETTLED = new Set(["imported", "rejected"]);

/** Digitise: photograph a handwritten order, check it beside the photo, add it (by voice, or by tap). */
export function Digitise({ onReady, onImported, pushed, onDone }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [note, setNote] = useState<ScannedNote | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ id: string; readback: string } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const announced = useRef(new Set<string>());

  const show = (next: ScannedNote) => {
    setNote(next);
    if (next.status === "needs_review" && !announced.current.has(next.id)) {
      announced.current.add(next.id);
      onReady(next);
    }
  };

  useEffect(() => {
    if (pushed && note && pushed.id === note.id) show(pushed);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pushed]);

  // Poll while Sarvam works (the event stream also pushes the result).
  useEffect(() => {
    if (!note || !WORKING.has(note.status)) return;
    const timer = window.setInterval(() => void api.note(note.id).then(show).catch(() => undefined), 1500);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [note?.id, note?.status]);

  // While it waits for review, re-check it: the owner may add or reject it by voice instead of here.
  useEffect(() => {
    if (!note || (note.status !== "needs_review" && note.status !== "approved")) return;
    const timer = window.setInterval(() => void api.note(note.id).then((n) => {
      if (n.status !== note.status) { setNote(n); if (n.status === "imported") onImported(); }
    }).catch(() => undefined), 2500);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [note?.id, note?.status]);

  // Settled: show the outcome briefly, then close the panel.
  useEffect(() => {
    if (!note || !SETTLED.has(note.status) || !onDone) return;
    const timer = window.setTimeout(onDone, 2200);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [note?.id, note?.status]);

  const pick = async (file: File | undefined) => {
    if (!file) return;
    setError(null); setMessage(null); setPending(null); setEdits({});
    setBusy("Uploading…");
    try {
      const { document, reused } = await api.uploadNote(await shrink(file), file.name);
      if (reused) setMessage(document.order_id ? `This exact photo was already added as ${document.order_id}.`
        : "This exact photo was already uploaded; showing it again.");
      show(document);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusy(null);
      if (input.current) input.current.value = "";
    }
  };

  const add = async () => {
    if (!note) return;
    setError(null);
    setBusy("Checking…");
    try {
      let current = note;
      const changed = Object.fromEntries(Object.entries(edits).filter(([k, v]) => String(note.fields[k]?.value ?? "") !== v));
      if (Object.keys(changed).length) current = await api.reviewNote(note.id, { fields: changed });
      setNote(current);
      setEdits({});
      const result = await api.importNote(current.id);
      if (result.data.pending_action_id) setPending({ id: result.data.pending_action_id, readback: result.data.readback ?? "" });
      else setMessage(result.summary);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not add it");
    } finally {
      setBusy(null);
    }
  };

  const confirm = async (yes: boolean) => {
    if (!pending || !note) return;
    setBusy(yes ? "Adding…" : null);
    try {
      if (yes) {
        await api.confirmAction(pending.id);
        const done = await api.note(note.id);
        setNote(done);
        setMessage(done.order_id ? `Added as order ${done.order_id}.` : "Added.");
        onImported();
      } else {
        await api.cancelAction(pending.id);
      }
      setPending(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not record it");
    } finally {
      setBusy(null);
    }
  };

  const reject = async () => {
    if (!note) return;
    setNote(await api.reviewNote(note.id, { reject: true }));
    setPending(null);
  };

  const flags = note ? flagged(note) : {};
  const value = (k: string) => edits[k] ?? String(note?.fields[k]?.value ?? "");
  const working = note && WORKING.has(note.status);
  const open = note && (note.status === "needs_review" || note.status === "approved");

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-end gap-2">
        <button className="rounded-full border border-line bg-surface px-3 py-1 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-50"
          disabled={!!busy || !!working} onClick={() => input.current?.click()}>
          {note ? "Scan another" : "Take photo / upload"}
        </button>
        <input ref={input} type="file" accept="image/*,application/pdf" capture="environment" className="hidden"
          onChange={(e) => void pick(e.target.files?.[0])} aria-label="Order note photo" />
      </div>
      {!note && !busy && <p className="text-xs text-muted">Photograph a handwritten order. Ceevaa reads it, you check it, nothing is added without your yes.</p>}
      {busy && <p className="text-sm text-muted">{busy}</p>}
      {working && <p className="text-sm text-muted">Reading the note with Sarvam Document AI…</p>}
      {error && <p className="text-sm text-crit" role="alert">{error}</p>}
      {message && note?.status !== "imported" && <p className="text-sm text-ok">{message}</p>}

      {note && !working && note.status !== "failed" && (
        <>
          {note.sample && (
            <p className="rounded-lg bg-warn-soft px-2 py-1.5 text-xs text-warn">
              Sample extraction — Sarvam unavailable{note.fallback_reason ? ` (${note.fallback_reason})` : ""}. These are not read from your photo.
            </p>
          )}
          {note.duplicate_of && note.status !== "imported" && (
            <p className="rounded-lg bg-warn-soft px-2 py-1.5 text-xs text-warn">Looks like a duplicate of order {note.duplicate_of}.</p>
          )}
          <div className="grid gap-3">
            <div className="relative overflow-hidden rounded-lg border border-line bg-surface-2">
              {note.mime.startsWith("image/")
                ? <img src={`/api/documents/${note.id}/file`} alt="The scanned note" className="block w-full" />
                : <a href={`/api/documents/${note.id}/file`} target="_blank" rel="noreferrer" className="block p-3 text-sm text-accent underline">Open the PDF</a>}
              {Object.entries(note.fields).map(([k, f]) => f.region && (
                <div key={k} title={LABELS[k]}
                  className={`pointer-events-none absolute border-2 ${flags[k] ? "border-crit" : "border-accent/60"}`}
                  style={{ left: `${f.region[0] * 100}%`, top: `${f.region[1] * 100}%`,
                           width: `${(f.region[2] - f.region[0]) * 100}%`, height: `${(f.region[3] - f.region[1]) * 100}%` }} />
              ))}
            </div>
            <div className="space-y-2">
              {EDITABLE.map((k) => (
                <label key={k} className="block text-xs">
                  <span className="flex justify-between text-muted">
                    <span>{LABELS[k]}</span>
                    {flags[k] ? <span className="text-crit">{flags[k]}</span>
                      : note.fields[k]?.confidence != null && <span>{Math.round((note.fields[k].confidence ?? 0) * 100)}%</span>}
                  </span>
                  <input value={value(k)} disabled={!open || !!pending}
                    onChange={(e) => setEdits({ ...edits, [k]: e.target.value })}
                    className={`mt-0.5 w-full rounded-lg border bg-surface px-2 py-1.5 text-sm ${flags[k] ? "border-crit" : "border-line"}`} />
                </label>
              ))}
            </div>
          </div>
          {open && !pending && (
            <div className="flex gap-2">
              <button className="rounded-full bg-accent px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50" disabled={!!busy} onClick={() => void add()}>
                Add this order
              </button>
              <button className="rounded-full border border-line px-3 py-1.5 text-sm" disabled={!!busy} onClick={() => void reject()}>Reject</button>
              <span className="self-center text-xs text-muted">or just say it</span>
            </div>
          )}
          {pending && (
            <div className="space-y-2 rounded-lg bg-surface-2 p-2 text-sm">
              <p>{pending.readback}</p>
              <div className="flex gap-2">
                <button className="rounded-full bg-accent px-3 py-1 text-sm font-semibold text-white" onClick={() => void confirm(true)}>Yes, add</button>
                <button className="rounded-full border border-line px-3 py-1 text-sm" onClick={() => void confirm(false)}>No</button>
              </div>
            </div>
          )}
          {note.status === "rejected" && <p className="text-sm text-muted">Rejected: this note will not be added. Closing…</p>}
          {note.status === "imported" && <p className="text-sm font-semibold text-ok">✓ Added as order {note.order_id}. Closing…</p>}
        </>
      )}
      {note?.status === "failed" && <p className="text-sm text-crit">{note.error ?? "The note could not be read."} Nothing was added.</p>}
    </div>
  );
}
