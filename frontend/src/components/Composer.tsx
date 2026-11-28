import { useState } from "react";
import { SendIcon } from "./Icons";

const EXAMPLES = ["Aaj ka business update", "1.2 kg butter use hua bulk cake mein", "Kal ke liye worry kyun?"];

/** Text fallback channel (always available; the only input in keyless mode). */
export function Composer({ disabled, onSend }: { disabled: boolean; onSend: (text: string) => void }) {
  const [text, setText] = useState("");
  const submit = (value: string) => {
    const message = value.trim();
    if (!message || disabled) return;
    onSend(message);
    setText("");
  };
  return (
    <form
      className="border-t border-line bg-surface/80 p-3 backdrop-blur"
      onSubmit={(e) => {
        e.preventDefault();
        submit(text);
      }}
    >
      <div className="flex items-center gap-2">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Hindi ya English mein likhiye…"
          className="min-w-0 flex-1 rounded-xl border border-line bg-bg px-3.5 py-2.5 text-sm outline-none placeholder:text-muted focus:border-accent focus:ring-2 focus:ring-accent/20"
          aria-label="Message Ceevaa"
          maxLength={500}
        />
        <button type="submit" className="btn-primary h-10 w-10 !px-0" disabled={disabled || !text.trim()} aria-label="Send">
          <SendIcon />
        </button>
      </div>
      <div className="mt-2 flex gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none]">
        {EXAMPLES.map((ex) => (
          <button
            key={ex}
            type="button"
            disabled={disabled}
            onClick={() => submit(ex)}
            className="chip shrink-0 border border-line bg-bg text-muted hover:text-ink"
          >
            {ex}
          </button>
        ))}
      </div>
    </form>
  );
}
