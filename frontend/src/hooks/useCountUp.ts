import { createElement, useEffect, useRef, useState } from "react";

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Smoothly interpolates numeric values using easeOutExpo while respecting reduced motion. */
export function useCountUp(target: number, durationMs = 1200): number {
  const safeTarget = Number.isFinite(target) ? target : 0;
  const [display, setDisplay] = useState<number>(safeTarget);
  const currentRef = useRef<number>(safeTarget);

  useEffect(() => {
    if (prefersReducedMotion()) {
      currentRef.current = safeTarget;
      setDisplay(safeTarget);
      return;
    }

    const from = currentRef.current;
    if (Math.abs(safeTarget - from) < 1e-6) {
      setDisplay(safeTarget);
      return;
    }

    let rafId = 0;
    const startTime = performance.now();

    const step = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / Math.max(1, durationMs));
      const eased = t >= 1 ? 1 : 1 - Math.pow(2, -10 * t);
      const next = from + (safeTarget - from) * eased;
      currentRef.current = next;
      setDisplay(next);
      if (t < 1) {
        rafId = window.requestAnimationFrame(step);
      } else {
        currentRef.current = safeTarget;
      }
    };

    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, [durationMs, safeTarget]);

  return display;
}

export interface AnimatedNumberProps {
  value: number;
  durationMs?: number;
  decimals?: number;
  prefix?: string;
  suffix?: string;
  formatter?: (val: number) => string;
  className?: string;
}

export function AnimatedNumber({
  value,
  durationMs = 1200,
  decimals = 0,
  prefix = "",
  suffix = "",
  formatter,
  className = "",
}: AnimatedNumberProps) {
  const animated = useCountUp(value, durationMs);
  const rendered = formatter
    ? formatter(animated)
    : decimals > 0
      ? animated.toFixed(decimals)
      : Math.round(animated).toLocaleString("ru-RU");

  return createElement(
    "span",
    { className: `tabular-nums ${className}` },
    `${prefix}${rendered}${suffix}`,
  );
}
