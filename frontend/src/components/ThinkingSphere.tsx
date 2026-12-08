import { useEffect, useMemo, useRef, useState } from "react";
import { useHubStore } from "../store/useHubStore";

export interface ThinkingSphereProps {
  state: "thinking" | "ready" | "idle";
  readyText?: string;
  color?: string;
  particleCount?: number;
  className?: string;
  interactive?: boolean;
}

const VERTEX_SHADER_SRC = `#version 300 es
in vec4 a;
in float b;
uniform vec2 uRes;
out float vA;
out float vS;
void main() {
  gl_Position = vec4(a.x / uRes.x * 2. - 1., 1. - a.y / uRes.y * 2., 0., 1.);
  gl_PointSize = a.z;
  vA = a.w;
  vS = max(b, 1.8 / a.z);
}`;

const FRAGMENT_SHADER_SRC = `#version 300 es
precision highp float;
uniform vec3 uCol;
in float vA;
in float vS;
out vec4 o;
void main() {
  float r = length(gl_PointCoord - .5) * 2.;
  float e = (1. - smoothstep(1. - vS, 1., r)) * vA;
  o = vec4(uCol * e, e);
}`;

function parseCssColorToRgb01(
  rawColor: string | undefined,
  fallbackElement: HTMLElement | null,
): [number, number, number] {
  const candidate =
    rawColor?.trim() ||
    (fallbackElement ? getComputedStyle(fallbackElement).color : "") ||
    "#3B2418";

  if (candidate.startsWith("#")) {
    let hex = candidate.slice(1);
    if (hex.length === 3) {
      hex = hex
        .split("")
        .map((c) => c + c)
        .join("");
    }
    if (hex.length >= 6) {
      const r = Number.parseInt(hex.slice(0, 2), 16);
      const g = Number.parseInt(hex.slice(2, 4), 16);
      const b = Number.parseInt(hex.slice(4, 6), 16);
      if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b)) {
        return [r / 255, g / 255, b / 255];
      }
    }
  }

  const rgbMatch = candidate.match(
    /rgba?\(\s*(\d+(?:\.\d+)?)\s*[, ]\s*(\d+(?:\.\d+)?)\s*[, ]\s*(\d+(?:\.\d+)?)/i,
  );
  if (rgbMatch) {
    return [
      Math.min(1, Number(rgbMatch[1]) / 255),
      Math.min(1, Number(rgbMatch[2]) / 255),
      Math.min(1, Number(rgbMatch[3]) / 255),
    ];
  }

  return [59 / 255, 36 / 255, 24 / 255];
}

function compileShader(
  gl: WebGL2RenderingContext,
  type: number,
  source: string,
): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function sampleTextTargets(
  text: string,
  width: number,
  height: number,
  count: number,
): { targets: Float32Array; delays: Float32Array } {
  const targets = new Float32Array(count * 2);
  const delays = new Float32Array(count);

  const safeW = Math.max(64, Math.floor(width));
  const safeH = Math.max(48, Math.floor(height));

  const offscreen = document.createElement("canvas");
  offscreen.width = safeW;
  offscreen.height = safeH;
  const ctx = offscreen.getContext("2d");
  if (!ctx) {
    for (let i = 0; i < count; i++) {
      targets[i * 2] = safeW * 0.5;
      targets[i * 2 + 1] = safeH * 0.5;
      delays[i] = 0;
    }
    return { targets, delays };
  }

  const displayText = text.trim() || "Готово.";
  let fs = Math.min(safeH * 0.54, Math.max(18, safeW * 0.22));
  const fontSpec = (size: number) =>
    `600 ${Math.round(size)}px "Segoe UI Variable Display", "Segoe UI", Inter, system-ui, sans-serif`;

  ctx.font = fontSpec(fs);
  const measured = ctx.measureText(displayText);
  if (measured.width > safeW * 0.84) {
    fs = Math.max(14, fs * ((safeW * 0.84) / Math.max(1, measured.width)));
  }

  ctx.clearRect(0, 0, safeW, safeH);
  ctx.font = fontSpec(fs);
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = "#000000";
  ctx.fillText(displayText, safeW * 0.5, safeH * 0.52);

  const img = ctx.getImageData(0, 0, safeW, safeH).data;
  const candidates: number[] = [];
  const step = safeW * safeH > 60_000 ? 2 : 1;

  for (let y = 0; y < safeH; y += step) {
    for (let x = 0; x < safeW; x += step) {
      const alpha = img[(y * safeW + x) * 4 + 3];
      if (alpha > 85) {
        candidates.push(x, y);
      }
    }
  }

  const numCandidates = candidates.length / 2;
  if (numCandidates === 0) {
    for (let i = 0; i < count; i++) {
      targets[i * 2] = safeW * 0.5;
      targets[i * 2 + 1] = safeH * 0.5;
      delays[i] = (i / Math.max(1, count)) * 0.3;
    }
    return { targets, delays };
  }

  // Deterministic stride sampling sorted gently left-to-right for crisp stagger
  const chosen: Array<{ x: number; y: number }> = new Array(count);
  const stride = numCandidates / count;
  for (let i = 0; i < count; i++) {
    const idx = Math.floor((i * stride) % numCandidates);
    const jitter = ((i * 19937) % 100) / 100 - 0.5;
    chosen[i] = {
      x: candidates[idx * 2] + jitter * 0.65,
      y: candidates[idx * 2 + 1] + (((i * 7919) % 100) / 100 - 0.5) * 0.65,
    };
  }
  chosen.sort((a, b) => a.x - b.x || a.y - b.y);

  let minX = Infinity;
  let maxX = -Infinity;
  for (let i = 0; i < count; i++) {
    if (chosen[i].x < minX) minX = chosen[i].x;
    if (chosen[i].x > maxX) maxX = chosen[i].x;
  }
  const spanX = Math.max(1, maxX - minX);

  for (let i = 0; i < count; i++) {
    targets[i * 2] = chosen[i].x;
    targets[i * 2 + 1] = chosen[i].y;
    delays[i] = ((chosen[i].x - minX) / spanX) * 0.28;
  }

  return { targets, delays };
}

export function ThinkingSphere({
  state,
  readyText = "Готово.",
  color = "#3B2418",
  particleCount = 1400,
  className = "",
  interactive = true,
}: ThinkingSphereProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });
  const [webglUnsupported, setWebglUnsupported] = useState(false);

  const stateRef = useRef(state);
  stateRef.current = state;

  const interactiveRef = useRef(interactive);
  interactiveRef.current = interactive;

  const readyTextRef = useRef(readyText);
  readyTextRef.current = readyText;

  const themeVariant = useHubStore((s) => s.themeVariant);
  const themeMode = useHubStore((s) => s.themeMode);
  const resolvedColor = useMemo(() => {
    const upper = color.trim().toUpperCase();
    const isWarmAccent =
      upper === "#7C3B1A" || upper === "#8C4A28" || upper === "#9E522A";
    const isDefaultInk = upper === "#3B2418";

    if (themeVariant === "alabaster") {
      if (isDefaultInk) return themeMode === "dark" ? "#E2E8F0" : "#1F2F42";
      if (isWarmAccent) return themeMode === "dark" ? "#93B4D8" : "#2E435A";
      return color;
    }
    if (themeVariant === "apple") {
      if (isDefaultInk) return themeMode === "dark" ? "#E6F2FF" : "#0A2A5E";
      if (isWarmAccent) return themeMode === "dark" ? "#5AACFF" : "#007AFF";
      return color;
    }

    if (themeMode !== "dark") return color;
    if (isDefaultInk) return "#EFE2D4";
    if (isWarmAccent) {
      return "#E29B6C";
    }
    return color;
  }, [color, themeMode, themeVariant]);

  const colorRgb = useMemo(
    () => parseCssColorToRgb01(resolvedColor, null),
    [resolvedColor],
  );
  const colorRef = useRef(colorRgb);
  colorRef.current = colorRgb;

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReducedMotion(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  // Refreshed text target callback ref so readyText updates trigger target resampling cleanly
  const resampleTargetsRef = useRef<(() => void) | null>(null);
  useEffect(() => {
    resampleTargetsRef.current?.();
  }, [readyText]);

  useEffect(() => {
    if (reducedMotion) return;

    const host = hostRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas) return;

    const gl = canvas.getContext("webgl2", {
      alpha: true,
      antialias: false,
      premultipliedAlpha: true,
      powerPreference: "low-power",
    });

    if (!gl) {
      setWebglUnsupported(true);
      return;
    }

    const vs = compileShader(gl, gl.VERTEX_SHADER, VERTEX_SHADER_SRC);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, FRAGMENT_SHADER_SRC);
    if (!vs || !fs) {
      if (vs) gl.deleteShader(vs);
      if (fs) gl.deleteShader(fs);
      setWebglUnsupported(true);
      return;
    }

    const prog = gl.createProgram();
    if (!prog) {
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      setWebglUnsupported(true);
      return;
    }

    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);

    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      gl.deleteProgram(prog);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      setWebglUnsupported(true);
      return;
    }

    const vao = gl.createVertexArray();
    const vbo = gl.createBuffer();
    if (!vao || !vbo) {
      if (vao) gl.deleteVertexArray(vao);
      if (vbo) gl.deleteBuffer(vbo);
      gl.deleteProgram(prog);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      setWebglUnsupported(true);
      return;
    }

    const N = Math.max(200, particleCount);
    const GA = Math.PI * (3 - Math.sqrt(5));
    const F = 520;

    // Precompute Fibonacci unit sphere points + deterministic phase offsets
    const bx = new Float32Array(N);
    const by = new Float32Array(N);
    const bz = new Float32Array(N);
    const swirlSign = new Float32Array(N);

    for (let i = 0; i < N; i++) {
      const y = 1 - (i / Math.max(1, N - 1)) * 2;
      const radiusAtY = Math.sqrt(Math.max(0, 1 - y * y));
      const theta = GA * i;
      bx[i] = Math.cos(theta) * radiusAtY;
      by[i] = y;
      bz[i] = Math.sin(theta) * radiusAtY;
      swirlSign[i] = i % 2 === 0 ? 1 : -1;
    }

    // State arrays per particle: interleaved [x, y, size, alpha, blur]
    const vData = new Float32Array(N * 5);
    const posX = new Float32Array(N);
    const posY = new Float32Array(N);
    const springU = new Float32Array(N);
    const springV = new Float32Array(N);
    const tx = new Float32Array(N);
    const ty = new Float32Array(N);
    const dl = new Float32Array(N);

    // Morph snapshot start points & Bezier control points
    const p0x = new Float32Array(N);
    const p0y = new Float32Array(N);
    const p1x = new Float32Array(N);
    const p1y = new Float32Array(N);
    const p2x = new Float32Array(N);
    const p2y = new Float32Array(N);

    let cssW = Math.max(120, host.clientWidth);
    let cssH = Math.max(64, host.clientHeight);
    let dpr = Math.min(2, window.devicePixelRatio || 1);

    const doResampleTargets = () => {
      const { targets, delays } = sampleTextTargets(
        readyTextRef.current,
        cssW,
        cssH,
        N,
      );
      for (let i = 0; i < N; i++) {
        tx[i] = targets[i * 2];
        ty[i] = targets[i * 2 + 1];
        dl[i] = delays[i];
      }
    };
    resampleTargetsRef.current = doResampleTargets;

    const resize = () => {
      cssW = Math.max(100, host.clientWidth);
      cssH = Math.max(60, host.clientHeight);
      dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(cssH * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
      doResampleTargets();
    };
    resize();

    // Pointer interaction state (hover repulsion + drag spin inertia)
    let yaw = 0;
    let pitch = 0.14;
    let yawV = 0;
    let pitchV = 0;
    let dragging = false;
    let lastDragX = 0;
    let lastDragY = 0;
    let mouseX = -9999;
    let mouseY = -9999;
    let pointerInside = false;

    const onPointerDown = (e: PointerEvent) => {
      if (!interactiveRef.current) return;
      dragging = true;
      lastDragX = e.clientX;
      lastDragY = e.clientY;
      canvas.setPointerCapture(e.pointerId);
    };
    const onPointerMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      mouseX = e.clientX - rect.left;
      mouseY = e.clientY - rect.top;
      pointerInside = true;

      if (dragging && interactiveRef.current) {
        const dx = e.clientX - lastDragX;
        const dy = e.clientY - lastDragY;
        lastDragX = e.clientX;
        lastDragY = e.clientY;
        yawV = dx * 0.012;
        pitchV = dy * 0.012;
        yaw += yawV;
        pitch = Math.max(-1.1, Math.min(1.1, pitch + pitchV));
      }
    };
    const onPointerUp = (e: PointerEvent) => {
      if (dragging) {
        dragging = false;
        try {
          canvas.releasePointerCapture(e.pointerId);
        } catch {
          // Ignore if already released
        }
      }
    };
    const onPointerLeave = () => {
      pointerInside = false;
      mouseX = -9999;
      mouseY = -9999;
    };

    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", onPointerUp);
    canvas.addEventListener("pointercancel", onPointerUp);
    canvas.addEventListener("pointerleave", onPointerLeave);

    const ro = new ResizeObserver(resize);
    ro.observe(host);

    // WebGL attributes & uniforms setup
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, vData.byteLength, gl.DYNAMIC_DRAW);

    const locA = gl.getAttribLocation(prog, "a");
    const locB = gl.getAttribLocation(prog, "b");
    if (locA >= 0) {
      gl.enableVertexAttribArray(locA);
      gl.vertexAttribPointer(locA, 4, gl.FLOAT, false, 20, 0);
    }
    if (locB >= 0) {
      gl.enableVertexAttribArray(locB);
      gl.vertexAttribPointer(locB, 1, gl.FLOAT, false, 20, 16);
    }

    const uResLoc = gl.getUniformLocation(prog, "uRes");
    const uColLoc = gl.getUniformLocation(prog, "uCol");

    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    let prevMode = stateRef.current === "ready" ? 1 : 0;
    let modeClock = 0;
    if (prevMode === 1) {
      for (let i = 0; i < N; i++) {
        springU[i] = 1;
        posX[i] = tx[i];
        posY[i] = ty[i];
      }
    }

    const snapMorphOrigin = (toReady: boolean) => {
      modeClock = 0;
      const cx = cssW * 0.5;
      const cy = cssH * 0.5;
      for (let i = 0; i < N; i++) {
        p0x[i] = posX[i] || cx;
        p0y[i] = posY[i] || cy;
        if (toReady) {
          springU[i] = 0;
          springV[i] = 0;
          const dx = tx[i] - p0x[i];
          const dy = ty[i] - p0y[i];
          const px = -dy * swirlSign[i];
          const py = dx * swirlSign[i];
          const swirlAmp = 0.28 + ((i * 37) % 100) / 280;
          p1x[i] = p0x[i] + dx * 0.25 + px * swirlAmp;
          p1y[i] = p0y[i] + dy * 0.25 + py * swirlAmp;
          p2x[i] = tx[i] - dx * 0.14 + px * 0.08;
          p2y[i] = ty[i] - Math.min(24, Math.abs(dy) * 0.25 + 8);
        }
      }
    };

    let rafId = 0;
    let lastNow = performance.now();
    let timeAcc = 0;
    let disposed = false;

    const tick = (now: number) => {
      if (disposed) return;

      if (document.hidden) {
        lastNow = now;
        rafId = window.requestAnimationFrame(tick);
        return;
      }

      const dt = Math.min(0.05, Math.max(0.001, (now - lastNow) / 1000));
      lastNow = now;
      timeAcc += dt;

      const curState = stateRef.current;
      const mode = curState === "ready" ? 1 : 0;
      if (mode !== prevMode) {
        snapMorphOrigin(mode === 1);
        prevMode = mode;
      }

      modeClock += dt;

      // Inertial rotation & spring pitch tilt from cursor
      if (!dragging) {
        const autoYaw =
          curState === "thinking" ? 0.42 : curState === "idle" ? 0.22 : 0.12;
        yawV *= Math.exp(-3.6 * dt);
        pitchV *= Math.exp(-4.5 * dt);
        yaw += (autoYaw + yawV * 12) * dt;

        const targetPitch =
          pointerInside && interactiveRef.current
            ? ((mouseY / Math.max(1, cssH)) - 0.5) * 0.42 + 0.12
            : 0.12;
        pitch += (targetPitch - pitch) * Math.min(1, dt * 4.5);
      }

      const cx = cssW * 0.5;
      const cy = cssH * 0.5;
      const tiltX =
        pointerInside && interactiveRef.current
          ? ((mouseX - cx) / Math.max(1, cx)) * 6
          : 0;
      const tiltY =
        pointerInside && interactiveRef.current
          ? ((mouseY - cy) / Math.max(1, cy)) * 4
          : 0;

      const R = Math.min(cssW * 0.36, cssH * 0.38);
      const zf = R * 0.75;
      const cyaw = Math.cos(yaw);
      const syaw = Math.sin(yaw);
      const cpitch = Math.cos(pitch);
      const spitch = Math.sin(pitch);

      const breatheScale = curState === "thinking" ? 1 : 0.62;
      const K_SPRING = 72;
      const C_DAMP = 11;

      for (let i = 0; i < N; i++) {
        const x0 = bx[i];
        const y0 = by[i];
        const z0 = bz[i];

        // Organic layered sinusoidal surface displacement nz
        const nz =
          (Math.sin(x0 * 3.1 + timeAcc * 1.9) * 0.055 +
            Math.cos(y0 * 3.7 - timeAcc * 1.4) * 0.045 +
            Math.sin(z0 * 2.9 + timeAcc * 2.2) * 0.04) *
          breatheScale;
        const rad = R * (1 + nz);

        // Rotate Y then X
        const rx = x0 * cyaw - z0 * syaw;
        const rz1 = x0 * syaw + z0 * cyaw;
        const ry = y0 * cpitch - rz1 * spitch;
        const rz = y0 * spitch + rz1 * cpitch;

        const depthZ = rz * rad;
        const persp = F / Math.max(120, F - depthZ);
        let sx = cx + tiltX + rx * rad * persp;
        let sy = cy + tiltY + ry * rad * persp;

        // Pointer hover repulsion within 64px radius
        if (pointerInside && interactiveRef.current && mode === 0) {
          const rdx = sx - mouseX;
          const rdy = sy - mouseY;
          const distSq = rdx * rdx + rdy * rdy;
          if (distSq < 64 * 64 && distSq > 0.01) {
            const dist = Math.sqrt(distSq);
            const push = (1 - dist / 64) * 14;
            sx += (rdx / dist) * push;
            sy += (rdy / dist) * push;
          }
        }

        // Depth-of-field size & alpha relative to focal plane zf
        const dofDist = Math.abs(depthZ - zf) / Math.max(1, R * 1.5);
        const depthNorm = Math.max(0, Math.min(1, (rz + 1) * 0.5));
        const sphereSize = (1.6 + depthNorm * 2.1 + dofDist * 1.4) * dpr;
        const sphereAlpha = Math.max(
          0.14,
          Math.min(0.95, 0.26 + depthNorm * 0.68 - dofDist * 0.25),
        );
        const sphereBlur = Math.max(0.18, Math.min(0.85, 0.22 + dofDist * 0.5));

        if (mode === 1) {
          if (modeClock >= dl[i]) {
            const acc = K_SPRING * (1 - springU[i]) - C_DAMP * springV[i];
            springV[i] += acc * dt;
            springU[i] += springV[i] * dt;
          }
          const t = springU[i];
          const omt = 1 - t;
          const omt2 = omt * omt;
          const t2 = t * t;
          const mx =
            omt2 * omt * p0x[i] +
            3 * omt2 * t * p1x[i] +
            3 * omt * t2 * p2x[i] +
            t2 * t * tx[i];
          const my =
            omt2 * omt * p0y[i] +
            3 * omt2 * t * p1y[i] +
            3 * omt * t2 * p2y[i] +
            t2 * t * ty[i];

          posX[i] = mx;
          posY[i] = my;

          const morphT = Math.max(0, Math.min(1, t));
          const targetDotSize = Math.max(1.8, Math.min(2.6, cssH * 0.02)) * dpr;
          vData[i * 5 + 0] = mx;
          vData[i * 5 + 1] = my;
          vData[i * 5 + 2] =
            sphereSize * (1 - morphT) + targetDotSize * morphT;
          vData[i * 5 + 3] = sphereAlpha * (1 - morphT) + 0.94 * morphT;
          vData[i * 5 + 4] = sphereBlur * (1 - morphT) + 0.28 * morphT;
        } else {
          // Smooth follow back onto rotated sphere if returning from Ready state
          if (modeClock < 0.75) {
            const kBack = Math.min(1, dt * 8);
            posX[i] = (posX[i] || sx) + (sx - (posX[i] || sx)) * kBack;
            posY[i] = (posY[i] || sy) + (sy - (posY[i] || sy)) * kBack;
          } else {
            posX[i] = sx;
            posY[i] = sy;
          }
          vData[i * 5 + 0] = posX[i];
          vData[i * 5 + 1] = posY[i];
          vData[i * 5 + 2] = sphereSize;
          vData[i * 5 + 3] = sphereAlpha;
          vData[i * 5 + 4] = sphereBlur;
        }
      }

      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(prog);
      if (uResLoc) gl.uniform2f(uResLoc, cssW, cssH);
      const [cr, cg, cb] = colorRef.current;
      if (uColLoc) gl.uniform3f(uColLoc, cr, cg, cb);

      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, vData);
      gl.drawArrays(gl.POINTS, 0, N);

      rafId = window.requestAnimationFrame(tick);
    };

    const onVisibility = () => {
      if (!document.hidden) {
        lastNow = performance.now();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);

    rafId = window.requestAnimationFrame(tick);

    return () => {
      disposed = true;
      window.cancelAnimationFrame(rafId);
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", onPointerUp);
      canvas.removeEventListener("pointercancel", onPointerUp);
      canvas.removeEventListener("pointerleave", onPointerLeave);
      resampleTargetsRef.current = null;

      gl.deleteBuffer(vbo);
      gl.deleteVertexArray(vao);
      gl.deleteProgram(prog);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
    };
  }, [particleCount, reducedMotion]);

  if (reducedMotion || webglUnsupported) {
    return (
      <div
        ref={hostRef}
        aria-label={state === "ready" ? readyText : "Анимация обработки"}
        className={`relative flex items-center justify-center ${className}`}
      >
        {state === "ready" ? (
          <span className="text-base font-semibold tracking-tight text-hub-text">
            {readyText}
          </span>
        ) : (
          <div className="relative flex h-12 w-12 items-center justify-center">
            <span className="absolute inset-0 rounded-full border border-[rgb(var(--hub-accent))]/45 bg-[rgb(var(--hub-accent))]/15" />
            <span
              className="h-5 w-5 rounded-full opacity-90"
              style={{
                background: `radial-gradient(circle at 35% 35%, ${resolvedColor}, rgb(var(--hub-accent)))`,
              }}
            />
          </div>
        )}
      </div>
    );
  }

  return (
    <div ref={hostRef} className={`relative overflow-hidden ${className}`}>
      <canvas
        ref={canvasRef}
        aria-label={
          state === "ready"
            ? readyText
            : "Интерактивная 3D-сфера OmniAI Hub"
        }
        className={`block h-full w-full ${
          interactive ? "cursor-grab active:cursor-grabbing" : "pointer-events-none"
        }`}
      />
    </div>
  );
}
