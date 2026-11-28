// Small inline icon set (stroke icons, currentColor) so the app needs no icon dependency.
type P = { className?: string };
const base = "h-4 w-4 shrink-0";
const S = (d: string) =>
  function Icon({ className = base }: P) {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"
        strokeLinejoin="round" className={className} aria-hidden="true">
        <path d={d} />
      </svg>
    );
  };

export const MicIcon = S("M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM19 11a7 7 0 0 1-14 0M12 18v3");
export const BellIcon = S("M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10.3 21a1.94 1.94 0 0 0 3.4 0");
export const SpeakerIcon = S("M11 5 6 9H2v6h4l5 4V5zM15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14");
export const MuteIcon = S("M11 5 6 9H2v6h4l5 4V5zM22 9l-6 6M16 9l6 6");
export const SendIcon = S("M22 2 11 13M22 2l-7 20-4-9-9-4 20-7z");
export const ClockIcon = S("M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2");
export const ResetIcon = S("M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5");
export const CheckIcon = S("M20 6 9 17l-5-5");
export const XIcon = S("M18 6 6 18M6 6l12 12");
export const SparkIcon = S("M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M5.6 18.4l2.8-2.8M15.6 8.4l2.8-2.8");
export const TruckIcon = S("M1 3h15v13H1zM16 8h4l3 3v5h-7M5.5 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18.5 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z");
export const InfoIcon = S("M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 16v-4M12 8h.01");
export const ChevronIcon = S("m6 9 6 6 6-6");
export const KeyIcon = S("M21 2l-2 2m-7.6 7.6a5.5 5.5 0 1 1-7.8 7.8 5.5 5.5 0 0 1 7.8-7.8zM15.5 7.5l3 3L22 7l-3-3");
