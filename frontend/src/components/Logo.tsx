/** Ceevaa mark: a "C" that is also a speech bubble, holding three voice bars. */
export function LogoMark({ size = 36, className = "" }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" className={className} role="img" aria-label="Ceevaa">
      <rect width="64" height="64" rx="18" className="fill-accent" />
      <path
        d="M44.7 20.3 A17 17 0 1 0 44.7 43.7"
        fill="none"
        className="stroke-accent-ink"
        strokeWidth="6"
        strokeLinecap="round"
      />
      <g className="fill-accent-ink">
        <rect x="24.5" y="27" width="4.5" height="10" rx="2.25" />
        <rect x="31.5" y="22" width="4.5" height="20" rx="2.25" />
        <rect x="38.5" y="28.5" width="4.5" height="7" rx="2.25" />
      </g>
    </svg>
  );
}

export function Wordmark() {
  return (
    <div className="flex items-center gap-2.5">
      <LogoMark size={34} />
      <div className="min-w-0 leading-tight">
        <div className="text-lg font-bold tracking-tight">Ceevaa</div>
        <div className="truncate text-xs text-muted">
          Sweet Crumbs Bakery<span className="hidden sm:inline"> · Hyderabad</span>
        </div>
      </div>
    </div>
  );
}
