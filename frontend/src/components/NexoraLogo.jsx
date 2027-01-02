import { useId } from 'react';

/**
 * Nexora AI brand logo mark derived directly from the official Nexora logo intro video:
 * Deep midnight navy (#000924) with luminous aqua-cyan (#01e5d4) -> azure (#5886c1)
 * -> violet (#774dc9) orbital ribbon "N" mark.
 *
 * Pass `onDark={true}` whenever rendered on a permanently dark surface (e.g. AuthPage)
 * so the wordmark stays crisp white regardless of light/dark workspace theme.
 */
export function NexoraLogo({
  size = 'md',
  showWordmark = true,
  showTagline = false,
  onDark = false,
  className = '',
}) {
  const gradId = useId();
  const iconSizes = {
    sm: 'h-7 w-7',
    md: 'h-9 w-9',
    lg: 'h-12 w-12',
    xl: 'h-16 w-16',
  };
  const textSizes = {
    sm: 'text-sm',
    md: 'text-base',
    lg: 'text-xl',
    xl: 'text-3xl',
  };

  const brandTextCls = onDark ? 'text-white' : 'text-slate-900 dark:text-white';
  const taglineCls = onDark
    ? 'text-[#b6d0ef]'
    : 'text-slate-600 dark:text-[#a6c4e8]';

  return (
    <span className={`inline-flex items-center gap-2.5 select-none ${className}`}>
      <span
        className={`relative inline-flex ${iconSizes[size] || iconSizes.md} shrink-0 items-center justify-center rounded-xl bg-[#040d27] shadow-[0_6px_22px_-6px_rgba(1,229,212,0.55),inset_0_1px_0_rgba(200,235,255,0.16)] overflow-hidden`}
        aria-hidden="true"
      >
        <span className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_30%_25%,rgba(1,229,212,0.22),transparent_60%),radial-gradient(circle_at_80%_80%,rgba(119,77,201,0.26),transparent_60%)]" />
        <svg viewBox="0 0 64 64" className="relative h-[78%] w-[78%]" fill="none">
          <defs>
            <linearGradient id={gradId} x1="10" y1="50" x2="54" y2="14" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#01e5d4" />
              <stop offset="52%" stopColor="#5886c1" />
              <stop offset="100%" stopColor="#8b5cf6" />
            </linearGradient>
          </defs>
          <path
            d="M14 48 C15 17 24 14 33 31 C42 48 48 46 51 16"
            stroke={`url(#${gradId})`}
            strokeWidth="5.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <ellipse
            cx="32"
            cy="33"
            rx="25"
            ry="10"
            transform="rotate(-14 32 33)"
            stroke={`url(#${gradId})`}
            strokeWidth="1.5"
            strokeOpacity="0.65"
          />
          <circle cx="15" cy="43" r="2.2" fill="#01e5d4" />
        </svg>
      </span>

      {showWordmark && (
        <span className="flex flex-col leading-tight">
          <span className={`inline-flex items-center gap-1.5 font-bold tracking-tight ${textSizes[size] || textSizes.md}`}>
            <span className={brandTextCls}>Nexora</span>
            <span className="nexora-gradient-text font-extrabold">AI</span>
          </span>
          {showTagline && (
            <span className={`text-[10px] font-medium tracking-wide ${taglineCls}`}>
              One AI. Endless Possibilities.
            </span>
          )}
        </span>
      )}
    </span>
  );
}
