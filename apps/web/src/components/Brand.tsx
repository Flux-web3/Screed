import Link from "next/link";
import { useId } from "react";

/** The approved mark (brand/screed-mark.svg), cropped to its bounds. */
export function BrandMark({ className = "brand__mark" }: { className?: string }) {
  // Each copy needs its own ids: a hidden header would otherwise blank the visible one.
  const id = useId();
  return (
    <svg className={className} viewBox="64 38 384 443" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient
          id={`${id}g`}
          x1="60"
          y1="60"
          x2="452"
          y2="452"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor="#18E0FF" />
          <stop offset="0.5" stopColor="#3A6BFF" />
          <stop offset="1" stopColor="#8B3DFF" />
        </linearGradient>
        <mask id={`${id}m`}>
          <polygon points="256,38 448,149 448,370 256,481 64,370 64,149" fill="#fff" />
          <g fill="none" stroke="#000" strokeWidth="24">
            <polyline points="318,150 246,112 128,180 128,340 40,391" />
            <polyline points="470,182 380,232 380,368 283,424 128,334" />
            <polyline points="200,232 290,284 380,232" />
          </g>
        </mask>
      </defs>
      <rect width="512" height="512" fill={`url(#${id}g)`} mask={`url(#${id}m)`} />
    </svg>
  );
}

export function Brand({ href = "/", label = "SCREED home" }: { href?: string; label?: string }) {
  return (
    <Link href={href} className="brand" aria-label={label}>
      <BrandMark />
      <span className="brand__word">SCREED</span>
    </Link>
  );
}
