/**
 * SVLV Liquid Glass engine (SVG feDiffuseLighting normal bevel + feDisplacementMap)
 * adapted for React 18 StrictMode, TypeScript, and dynamic layouts.
 */

const SVG_FILTER_ID = "lg";
const SVG_CONTAINER_ID = "lg-svg";
const STYLE_ELEMENT_ID = "lg-style";

interface CachedMetrics {
  img: string;
  r: string;
  size: string;
  pos: string;
}

function detectWebKitOnly(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent;
  return (
    /AppleWebKit/i.test(ua) &&
    !/Chrome|Chromium|Edg|CriOS|FxiOS|OPR/i.test(ua)
  );
}

function ensureSvgFilterAndStyles(isWebKit: boolean): void {
  if (typeof document === "undefined") return;

  if (!document.getElementById(SVG_FILTER_ID)) {
    const scale = isWebKit ? 30 : -30;
    const svgNs = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNs, "svg");
    svg.id = SVG_CONTAINER_ID;
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("width", "0");
    svg.setAttribute("height", "0");
    svg.style.cssText =
      "position:fixed;left:-9999px;top:-9999px;width:0;height:0;pointer-events:none;overflow:hidden";

    svg.innerHTML = `<defs><filter id="${SVG_FILTER_ID}" x="-10%" y="-10%" width="120%" height="120%" color-interpolation-filters="sRGB"><feGaussianBlur in="SourceAlpha" stdDeviation="5" result="blur"/><feDiffuseLighting in="blur" surfaceScale="7" diffuseConstant=".7071" lighting-color="#ff0000" result="dx"><feDistantLight azimuth="0" elevation="45"/></feDiffuseLighting><feDiffuseLighting in="blur" surfaceScale="7" diffuseConstant=".7071" lighting-color="#00ff00" result="dy"><feDistantLight azimuth="90" elevation="45"/></feDiffuseLighting><feComposite in="dx" in2="dy" operator="arithmetic" k1="0" k2="1" k3="1" k4="0" result="map"/><feDisplacementMap in="SourceGraphic" in2="map" scale="${scale}" xChannelSelector="R" yChannelSelector="G" result="disp"/><feColorMatrix in="disp" type="saturate" values="1.4"/></filter></defs>`;

    document.body.appendChild(svg);
  }

  if (!document.getElementById(STYLE_ELEMENT_ID)) {
    const defaultBlur = isWebKit ? "0px" : "2px";
    const style = document.createElement("style");
    style.id = STYLE_ELEMENT_ID;
    style.textContent = `
.lg-on {
  isolation: isolate;
  backdrop-filter: none !important;
  -webkit-backdrop-filter: none !important;
}
.lg-on > i.lg {
  position: absolute;
  inset: 0;
  z-index: -2;
  border-radius: inherit;
  pointer-events: none;
  background: var(--img) var(--pos) / var(--size) no-repeat;
  filter: url(#${SVG_FILTER_ID}) var(--lg-extra-filter, blur(${defaultBlur}));
  clip-path: inset(0 round var(--r));
}
.lg-on > i.lg-tint {
  position: absolute;
  inset: 0;
  z-index: -1;
  border-radius: inherit;
  pointer-events: none;
  background: var(--lg-tint, transparent);
  box-shadow: var(
    --lg-rim,
    inset 1.5px 1.5px 0.5px -0.5px rgba(255, 255, 255, 0.6),
    inset -1px -1px 0.5px -0.5px rgba(255, 255, 255, 0.35),
    inset 0 0 0 0.5px rgba(255, 255, 255, 0.16)
  );
}
`.trim();
    document.body.appendChild(style);
  }
}

function isInternalLensNode(node: Node): boolean {
  if (!(node instanceof HTMLElement)) return false;
  if (node.tagName !== "I") return false;
  return node.classList.contains("lg") || node.classList.contains("lg-tint");
}

function hasRelevantMutations(records: MutationRecord[]): boolean {
  for (const rec of records) {
    for (const node of rec.addedNodes) {
      if (!isInternalLensNode(node)) return true;
    }
    for (const node of rec.removedNodes) {
      if (!isInternalLensNode(node)) return true;
    }
  }
  return false;
}

export function initLiquidGlass(
  wall: HTMLElement,
  selector: string,
): () => void {
  const isWebKit = detectWebKitOnly();
  ensureSvgFilterAndStyles(isWebKit);

  let rafId = 0;
  let disposed = false;
  let isMutating = false;

  const managedEls = new Set<HTMLElement>();
  const positionPatched = new WeakSet<HTMLElement>();
  const observedTargets = new WeakSet<Element>();
  const metricsCache = new WeakMap<HTMLElement, CachedMetrics>();

  const update = () => {
    rafId = 0;
    if (disposed || !wall.isConnected) return;

    // Pass 1: Read-only geometric & computed style batch (zero interleaved writes)
    const wallRect = wall.getBoundingClientRect();
    const wallStyle = getComputedStyle(wall);
    const wallImg = wallStyle.backgroundImage;
    if (
      !wallImg ||
      wallImg === "none" ||
      wallRect.width <= 0 ||
      wallRect.height <= 0
    ) {
      return;
    }

    const sizeStr = `${wallRect.width}px ${wallRect.height}px`;
    const candidates = Array.from(
      document.querySelectorAll<HTMLElement>(selector),
    );

    const pending = candidates.map((el) => {
      const rect = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      const borderLeft = parseFloat(cs.borderLeftWidth) || 0;
      const borderTop = parseFloat(cs.borderTopWidth) || 0;
      const radius = cs.borderRadius || "0px";
      const posX = wallRect.left - rect.left - borderLeft;
      const posY = wallRect.top - rect.top - borderTop;
      const posStr = `${posX}px ${posY}px`;
      const isStatic = cs.position === "static";
      const existingLg = el.querySelector<HTMLElement>(":scope > i.lg");
      const existingTint = el.querySelector<HTMLElement>(":scope > i.lg-tint");
      return {
        el,
        isStatic,
        existingLg,
        existingTint,
        metrics: {
          img: wallImg,
          r: radius,
          size: sizeStr,
          pos: posStr,
        },
      };
    });

    // Pass 2: DOM writes only where missing or changed
    isMutating = true;
    try {
      for (const item of pending) {
        const { el, isStatic, existingLg, existingTint, metrics } = item;

        if (!observedTargets.has(el)) {
          observedTargets.add(el);
          ro.observe(el);
        }

        if (isStatic) {
          el.style.position = "relative";
          positionPatched.add(el);
        }

        if (!el.classList.contains("lg-on")) {
          el.classList.add("lg-on");
        }
        managedEls.add(el);

        let tintEl = existingTint;
        if (!tintEl) {
          tintEl = document.createElement("i");
          tintEl.className = "lg-tint";
          tintEl.setAttribute("aria-hidden", "true");
          el.prepend(tintEl);
        }

        let lgEl = existingLg;
        if (!lgEl) {
          lgEl = document.createElement("i");
          lgEl.className = "lg";
          lgEl.setAttribute("aria-hidden", "true");
          el.prepend(lgEl);
        }

        const prev = metricsCache.get(el);
        if (!prev || prev.img !== metrics.img) {
          lgEl.style.setProperty("--img", metrics.img);
        }
        if (!prev || prev.r !== metrics.r) {
          lgEl.style.setProperty("--r", metrics.r);
        }
        if (!prev || prev.size !== metrics.size) {
          lgEl.style.setProperty("--size", metrics.size);
        }
        if (!prev || prev.pos !== metrics.pos) {
          lgEl.style.setProperty("--pos", metrics.pos);
        }
        metricsCache.set(el, metrics);
      }

      for (const tracked of managedEls) {
        if (!tracked.isConnected) {
          managedEls.delete(tracked);
        }
      }
    } finally {
      isMutating = false;
    }
  };

  const schedule = () => {
    if (disposed || rafId !== 0) return;
    rafId = window.requestAnimationFrame(update);
  };

  const ro = new ResizeObserver(schedule);
  ro.observe(document.body);
  ro.observe(wall);

  const mo = new MutationObserver((records) => {
    if (isMutating) return;
    if (hasRelevantMutations(records)) {
      schedule();
    }
  });
  mo.observe(document.body, { childList: true, subtree: true });

  window.addEventListener("resize", schedule, { passive: true });
  window.addEventListener("scroll", schedule, { capture: true, passive: true });

  // Run immediately so first paint has aligned refraction lenses
  update();

  return () => {
    disposed = true;
    if (rafId !== 0) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    ro.disconnect();
    mo.disconnect();
    window.removeEventListener("resize", schedule);
    window.removeEventListener("scroll", schedule, { capture: true });

    for (const el of managedEls) {
      el.classList.remove("lg-on");
      if (positionPatched.has(el)) {
        el.style.position = "";
      }
      el.querySelector(":scope > i.lg")?.remove();
      el.querySelector(":scope > i.lg-tint")?.remove();
    }
    managedEls.clear();
  };
}
