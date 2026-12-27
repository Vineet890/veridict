import React from "react";

/**
 * Wrapper kept for API compatibility with section layouts.
 * Below-the-fold content stays immediately visible so anchor jumps,
 * prints, and slow scrolling never show blank white/dark bands.
 */
export function Reveal({
  children,
  className = "",
}: {
  children: React.ReactNode;
  delay?: number;
  className?: string;
}) {
  return <div className={`reveal ${className}`}>{children}</div>;
}
