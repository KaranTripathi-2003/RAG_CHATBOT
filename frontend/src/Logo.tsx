export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#2457d6" />
      <path d="M9 10h14M9 16h9" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
      <circle cx="22" cy="22" r="3" fill="#f5a524" />
    </svg>
  );
}
