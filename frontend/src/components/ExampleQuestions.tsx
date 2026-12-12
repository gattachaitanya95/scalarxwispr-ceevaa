/** Home screen: questions that start the high-value flows when tapped (or just say them). */
export const EXAMPLES = [
  "Aaj ka business update?",
  "Kal ke orders ho payenge?",
  "Agar kal 150 cupcakes ka order aaye toh?",
  "Maine 1 kg butter use kiya",
];

export function ExampleQuestions({ onAsk, disabled }: { onAsk: (q: string) => void; disabled?: boolean }) {
  return (
    <div className="w-full max-w-sm text-center">
      <div className="label mb-2">Try asking, or say it in any language</div>
      <div className="flex flex-wrap justify-center gap-2">
        {EXAMPLES.map((q) => (
          <button key={q} disabled={disabled} onClick={() => onAsk(q)}
            className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm hover:border-accent hover:text-accent disabled:opacity-50">
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
