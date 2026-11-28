// Stroke icons drawn inline so they look the same on every machine (no emoji).
const svg = (size: number, children: React.ReactNode) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    {children}
  </svg>
);

export const MicIcon = ({ size = 28 }: { size?: number }) =>
  svg(size, <>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0" />
    <path d="M12 18v3" />
  </>);

export const CameraIcon = ({ size = 28 }: { size?: number }) =>
  svg(size, <>
    <rect x="3" y="7" width="13" height="11" rx="2" />
    <path d="M16 11l5-3v9l-5-3" />
  </>);

export const SlashIcon = ({ size = 28 }: { size?: number }) => svg(size, <path d="M4 4l16 16" />);
