import React from "react";

interface Props {
  size?: number;
  className?: string;
}

/** Sleek geometric PulseGym emblem: dark metallic squircle, subtle barbell plates & glowing emerald-cyan ECG pulse. */
export const PulseGymLogo: React.FC<Props> = ({ size = 36, className = "" }) => {
  const uid = React.useId().replace(/:/g, "");
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-label="PulseGym Logo"
    >
      <defs>
        <linearGradient id={`bg_${uid}`} x1="6" y1="4" x2="58" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#162238" />
          <stop offset="100%" stopColor="#090f1d" />
        </linearGradient>
        <linearGradient id={`rim_${uid}`} x1="4" y1="4" x2="60" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#34d399" stopOpacity="0.55" />
          <stop offset="50%" stopColor="#22d3ee" stopOpacity="0.25" />
          <stop offset="100%" stopColor="#0ea5e9" stopOpacity="0.5" />
        </linearGradient>
        <linearGradient id={`pulse_${uid}`} x1="12" y1="32" x2="52" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#34d399" />
          <stop offset="55%" stopColor="#2dd4bf" />
          <stop offset="100%" stopColor="#38bdf8" />
        </linearGradient>
        <filter id={`glow_${uid}`} x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="2.2" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>

      {/* Outer dark-glass squircle */}
      <rect x="2" y="2" width="60" height="60" rx="16" fill={`url(#bg_${uid})`} stroke={`url(#rim_${uid})`} strokeWidth="1.75" />

      {/* Subtle top specular highlight */}
      <path d="M16 5.5H48" stroke="#ffffff" strokeOpacity="0.14" strokeWidth="1.2" strokeLinecap="round" />

      {/* Minimalist flanking barbell weight plates */}
      <rect x="9.5" y="22" width="3.5" height="20" rx="1.75" fill="#94a3b8" fillOpacity="0.55" />
      <rect x="14.5" y="25.5" width="2.5" height="13" rx="1.25" fill="#cbd5e1" fillOpacity="0.7" />
      <rect x="47" y="25.5" width="2.5" height="13" rx="1.25" fill="#cbd5e1" fillOpacity="0.7" />
      <rect x="51" y="22" width="3.5" height="20" rx="1.75" fill="#94a3b8" fillOpacity="0.55" />

      {/* Glowing Pulse / Barbell Bridge */}
      <path
        d="M17 32H23.5L27.5 21L33 44L37.5 27.5L40.5 32H47"
        stroke={`url(#pulse_${uid})`}
        strokeWidth="3.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        filter={`url(#glow_${uid})`}
      />
    </svg>
  );
};
