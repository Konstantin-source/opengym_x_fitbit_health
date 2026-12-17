import React from "react";

interface Props {
  size?: number;
  className?: string;
}

/** Clean minimalist gradient circle emblem for Sport. */
export const PulseGymLogo: React.FC<Props> = ({ size = 32, className = "" }) => {
  const uid = React.useId().replace(/:/g, "");
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-label="Sport Logo"
    >
      <defs>
        <linearGradient id={`orb_${uid}`} x1="3" y1="3" x2="33" y2="33" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#5ea88a" />
          <stop offset="52%" stopColor="#89bfa4" />
          <stop offset="100%" stopColor="#d98b5f" />
        </linearGradient>
        <radialGradient id={`sheen_${uid}`} cx="32%" cy="28%" r="60%">
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="18" cy="18" r="16" fill={`url(#orb_${uid})`} />
      <circle cx="18" cy="18" r="16" fill={`url(#sheen_${uid})`} />
    </svg>
  );
};
