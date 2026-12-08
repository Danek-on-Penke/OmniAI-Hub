import {
  BookOpen,
  Compass,
  Folder,
  Maximize2,
  Minus,
  Pencil,
  Plus,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { useHubStore, type ThemeMode, type ThemeVariant } from "../store/useHubStore";
import type {
  ObsidianGraphEdge,
  ObsidianGraphNode,
  ObsidianGraphResponse,
} from "../types/api";

export interface ObsidianGraphCanvasProps {
  graph: ObsidianGraphResponse | undefined;
  isLoading?: boolean;
  compact?: boolean;
  folderFilter?: string;
  tagFilter?: string;
  selectedNodeId?: string | null;
  onSelectNode?: (node: ObsidianGraphNode | null) => void;
  onOpenNote?: (relPath: string, title?: string) => void;
  onEditNote?: (relPath: string, title?: string) => void;
  onCreateNote?: (relPath: string, title?: string) => void;
  onSendToChat?: (relPath: string, title: string) => void;
  onConfigureVault?: () => void;
  showInspectorCard?: boolean;
  className?: string;
}

interface SimNode extends ObsidianGraphNode {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  fx: number | null;
  fy: number | null;
}

interface SimEdge {
  source: SimNode;
  target: SimNode;
  kind: ObsidianGraphEdge["kind"];
}

const DEMO_GRAPH_DATA: ObsidianGraphResponse = {
  vault_configured: true,
  nodes: [
    {
      id: "OmniAI Hub.md",
      title: "OmniAI Hub",
      path: "OmniAI Hub.md",
      folder: "",
      tags: ["core", "architecture"],
      degree: 5,
      unresolved: false,
    },
    {
      id: "Architecture/Obsidian RAG.md",
      title: "Obsidian RAG",
      path: "Architecture/Obsidian RAG.md",
      folder: "Architecture",
      tags: ["rag", "sqlite-vec", "fts5"],
      degree: 4,
      unresolved: false,
    },
    {
      id: "Architecture/Proxy Isolation.md",
      title: "Proxy Isolation",
      path: "Architecture/Proxy Isolation.md",
      folder: "Architecture",
      tags: ["network", "security"],
      degree: 3,
      unresolved: false,
    },
    {
      id: "Architecture/ConPTY Orchestrator.md",
      title: "ConPTY Orchestrator",
      path: "Architecture/ConPTY Orchestrator.md",
      folder: "Architecture",
      tags: ["orchestrator", "windows11"],
      degree: 3,
      unresolved: false,
    },
    {
      id: "Architecture/Smart-Handoff.md",
      title: "Smart-Handoff",
      path: "Architecture/Smart-Handoff.md",
      folder: "Architecture",
      tags: ["mv3", "handoff"],
      degree: 2,
      unresolved: false,
    },
    {
      id: "UI/Liquid Glass Specs.md",
      title: "Liquid Glass UI",
      path: "UI/Liquid Glass Specs.md",
      folder: "UI",
      tags: ["design", "glass"],
      degree: 2,
      unresolved: false,
    },
    {
      id: "Daily/Release Checklist.md",
      title: "Чек-лист релиза",
      path: "Daily/Release Checklist.md",
      folder: "Daily",
      tags: ["qa", "release"],
      degree: 3,
      unresolved: false,
    },
    {
      id: "unresolved:voice pipeline v2",
      title: "Voice Pipeline v2",
      path: "Voice Pipeline v2.md",
      folder: "",
      tags: [],
      degree: 1,
      unresolved: true,
    },
  ],
  edges: [
    {
      source: "OmniAI Hub.md",
      target: "Architecture/Obsidian RAG.md",
      kind: "wikilink",
    },
    {
      source: "OmniAI Hub.md",
      target: "Architecture/Proxy Isolation.md",
      kind: "wikilink",
    },
    {
      source: "OmniAI Hub.md",
      target: "Architecture/ConPTY Orchestrator.md",
      kind: "wikilink",
    },
    {
      source: "OmniAI Hub.md",
      target: "UI/Liquid Glass Specs.md",
      kind: "markdown",
    },
    {
      source: "OmniAI Hub.md",
      target: "Architecture/Smart-Handoff.md",
      kind: "wikilink",
    },
    {
      source: "Architecture/Obsidian RAG.md",
      target: "Architecture/Proxy Isolation.md",
      kind: "wikilink",
    },
    {
      source: "Architecture/Obsidian RAG.md",
      target: "Daily/Release Checklist.md",
      kind: "markdown",
    },
    {
      source: "Architecture/ConPTY Orchestrator.md",
      target: "Architecture/Proxy Isolation.md",
      kind: "wikilink",
    },
    {
      source: "Architecture/ConPTY Orchestrator.md",
      target: "Daily/Release Checklist.md",
      kind: "wikilink",
    },
    {
      source: "UI/Liquid Glass Specs.md",
      target: "Daily/Release Checklist.md",
      kind: "markdown",
    },
    {
      source: "Architecture/Smart-Handoff.md",
      target: "unresolved:voice pipeline v2",
      kind: "wikilink",
    },
    {
      source: "Architecture/Obsidian RAG.md",
      target: "Architecture/ConPTY Orchestrator.md",
      kind: "wikilink",
    },
  ],
  stats: {
    total_nodes: 8,
    total_edges: 12,
    folders: ["Architecture", "Daily", "UI"],
  },
};

function computeNodeRadius(degree: number): number {
  return Math.min(14.5, 4.8 + Math.sqrt(Math.max(0, degree)) * 2.15);
}

interface GraphPalette {
  gridDot: string;
  edgeActive: string;
  edgeShadow: string;
  edgeDim: string;
  edgeNormal: string;
  focusHalo: string;
  unresolvedBg: string;
  unresolvedFocusBorder: string;
  unresolvedBorder: string;
  hubNode: string;
  regularNode: string;
  nodeShadow: string;
  nodeFocusStroke: string;
  nodeStroke: string;
  labelBg: string;
  labelBorder: string;
  labelFocusText: string;
  labelUnresolved: string;
  labelText: string;
}

const GRAPH_PALETTES: Record<ThemeVariant, Record<ThemeMode, GraphPalette>> = {
  smoked: {
    light: {
      gridDot: "rgba(96, 68, 48, 0.14)",
      edgeActive: "rgba(181, 104, 64, 0.85)",
      edgeShadow: "rgba(181, 104, 64, 0.42)",
      edgeDim: "rgba(104, 72, 50, 0.07)",
      edgeNormal: "rgba(104, 72, 50, 0.22)",
      focusHalo: "rgba(181, 104, 64, 0.22)",
      unresolvedBg: "rgba(250, 246, 241, 0.86)",
      unresolvedFocusBorder: "#7C3B1A",
      unresolvedBorder: "rgba(158, 82, 42, 0.72)",
      hubNode: "#B56840",
      regularNode: "#4A3426",
      nodeShadow: "rgba(158, 82, 42, 0.35)",
      nodeFocusStroke: "#FFFAF4",
      nodeStroke: "rgba(255, 250, 244, 0.72)",
      labelBg: "rgba(250, 246, 241, 0.92)",
      labelBorder: "rgba(158, 82, 42, 0.35)",
      labelFocusText: "#1A120D",
      labelUnresolved: "#6A5344",
      labelText: "#2D1E15",
    },
    dark: {
      gridDot: "rgba(226, 178, 144, 0.14)",
      edgeActive: "rgba(226, 142, 92, 0.92)",
      edgeShadow: "rgba(226, 142, 92, 0.48)",
      edgeDim: "rgba(226, 178, 144, 0.08)",
      edgeNormal: "rgba(226, 178, 144, 0.24)",
      focusHalo: "rgba(217, 138, 92, 0.28)",
      unresolvedBg: "rgba(28, 21, 18, 0.90)",
      unresolvedFocusBorder: "#F0B084",
      unresolvedBorder: "rgba(223, 142, 92, 0.78)",
      hubNode: "#D98A5C",
      regularNode: "#9A7D6A",
      nodeShadow: "rgba(217, 138, 92, 0.45)",
      nodeFocusStroke: "#FFFAF4",
      nodeStroke: "rgba(255, 240, 224, 0.56)",
      labelBg: "rgba(24, 18, 15, 0.94)",
      labelBorder: "rgba(218, 138, 86, 0.48)",
      labelFocusText: "#F5EFE8",
      labelUnresolved: "#B8A89A",
      labelText: "#F0E6DC",
    },
  },
  alabaster: {
    light: {
      gridDot: "rgba(46, 67, 90, 0.14)",
      edgeActive: "rgba(46, 67, 90, 0.85)",
      edgeShadow: "rgba(46, 67, 90, 0.36)",
      edgeDim: "rgba(46, 67, 90, 0.08)",
      edgeNormal: "rgba(46, 67, 90, 0.22)",
      focusHalo: "rgba(46, 67, 90, 0.20)",
      unresolvedBg: "rgba(246, 248, 250, 0.90)",
      unresolvedFocusBorder: "#1F2F42",
      unresolvedBorder: "rgba(46, 67, 90, 0.68)",
      hubNode: "#2E435A",
      regularNode: "#4A5A6E",
      nodeShadow: "rgba(46, 67, 90, 0.32)",
      nodeFocusStroke: "#FFFFFF",
      nodeStroke: "rgba(255, 255, 255, 0.82)",
      labelBg: "rgba(246, 248, 250, 0.94)",
      labelBorder: "rgba(46, 67, 90, 0.34)",
      labelFocusText: "#14171C",
      labelUnresolved: "#5E6978",
      labelText: "#1E2530",
    },
    dark: {
      gridDot: "rgba(156, 184, 214, 0.14)",
      edgeActive: "rgba(147, 180, 216, 0.90)",
      edgeShadow: "rgba(88, 122, 158, 0.46)",
      edgeDim: "rgba(156, 184, 214, 0.08)",
      edgeNormal: "rgba(156, 184, 214, 0.24)",
      focusHalo: "rgba(88, 122, 158, 0.28)",
      unresolvedBg: "rgba(17, 20, 25, 0.90)",
      unresolvedFocusBorder: "#BFD6EE",
      unresolvedBorder: "rgba(156, 184, 214, 0.72)",
      hubNode: "#7BA0C8",
      regularNode: "#6E7F94",
      nodeShadow: "rgba(88, 122, 158, 0.44)",
      nodeFocusStroke: "#FFFFFF",
      nodeStroke: "rgba(232, 240, 250, 0.56)",
      labelBg: "rgba(17, 20, 25, 0.94)",
      labelBorder: "rgba(156, 184, 214, 0.46)",
      labelFocusText: "#F2F5F8",
      labelUnresolved: "#9AA7B8",
      labelText: "#E2E8F0",
    },
  },
  apple: {
    light: {
      gridDot: "rgba(0, 122, 255, 0.12)",
      edgeActive: "rgba(0, 122, 255, 0.88)",
      edgeShadow: "rgba(0, 122, 255, 0.38)",
      edgeDim: "rgba(11, 13, 18, 0.07)",
      edgeNormal: "rgba(0, 122, 255, 0.22)",
      focusHalo: "rgba(0, 122, 255, 0.22)",
      unresolvedBg: "rgba(255, 255, 255, 0.88)",
      unresolvedFocusBorder: "#0058C4",
      unresolvedBorder: "rgba(0, 122, 255, 0.68)",
      hubNode: "#007AFF",
      regularNode: "#2C425E",
      nodeShadow: "rgba(0, 122, 255, 0.34)",
      nodeFocusStroke: "#FFFFFF",
      nodeStroke: "rgba(255, 255, 255, 0.88)",
      labelBg: "rgba(255, 255, 255, 0.92)",
      labelBorder: "rgba(0, 122, 255, 0.34)",
      labelFocusText: "#0B0D12",
      labelUnresolved: "#5A6474",
      labelText: "#0B0D12",
    },
    dark: {
      gridDot: "rgba(90, 172, 255, 0.14)",
      edgeActive: "rgba(10, 132, 255, 0.92)",
      edgeShadow: "rgba(10, 132, 255, 0.50)",
      edgeDim: "rgba(220, 232, 252, 0.08)",
      edgeNormal: "rgba(90, 172, 255, 0.24)",
      focusHalo: "rgba(10, 132, 255, 0.28)",
      unresolvedBg: "rgba(14, 19, 32, 0.90)",
      unresolvedFocusBorder: "#82C2FF",
      unresolvedBorder: "rgba(90, 172, 255, 0.74)",
      hubNode: "#0A84FF",
      regularNode: "#6482AE",
      nodeShadow: "rgba(10, 132, 255, 0.48)",
      nodeFocusStroke: "#FFFFFF",
      nodeStroke: "rgba(255, 255, 255, 0.60)",
      labelBg: "rgba(14, 19, 32, 0.94)",
      labelBorder: "rgba(90, 172, 255, 0.48)",
      labelFocusText: "#FFFFFF",
      labelUnresolved: "#99AECB",
      labelText: "#E6EFFB",
    },
  },
};

export function ObsidianGraphCanvas({
  graph,
  isLoading = false,
  compact = false,
  folderFilter = "",
  tagFilter = "",
  selectedNodeId: controlledSelectedId,
  onSelectNode,
  onOpenNote,
  onEditNote,
  onCreateNote,
  onSendToChat,
  onConfigureVault,
  showInspectorCard = true,
  className = "",
}: ObsidianGraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const themeVariant = useHubStore((s) => s.themeVariant);
  const themeMode = useHubStore((s) => s.themeMode);
  const themeVariantRef = useRef(themeVariant);
  const themeModeRef = useRef(themeMode);
  themeVariantRef.current = themeVariant;
  themeModeRef.current = themeMode;

  const [demoMode, setDemoMode] = useState(false);
  const [internalSelectedId, setInternalSelectedId] = useState<string | null>(
    null,
  );
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [isDraggingNode, setIsDraggingNode] = useState(false);
  const [isPanningCanvas, setIsPanningCanvas] = useState(false);
  const [zoomPct, setZoomPct] = useState(100);

  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReducedMotion(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const hasRealVaultData = Boolean(
    graph?.vault_configured && graph.nodes.length > 0,
  );
  const isShowingDemo = !hasRealVaultData && demoMode;
  const activeSource = hasRealVaultData
    ? graph!
    : isShowingDemo
      ? DEMO_GRAPH_DATA
      : null;

  const selectedId =
    controlledSelectedId !== undefined ? controlledSelectedId : internalSelectedId;

  const filteredData = useMemo(() => {
    if (!activeSource) {
      return { nodes: [] as ObsidianGraphNode[], edges: [] as ObsidianGraphEdge[] };
    }
    const cleanFolder = folderFilter.trim().toLowerCase();
    const cleanTag = tagFilter.trim().replace(/^#/, "").toLowerCase();

    const filteredNodes = activeSource.nodes.filter((node) => {
      if (cleanFolder) {
        const nf = node.folder.toLowerCase();
        if (nf !== cleanFolder && !nf.startsWith(`${cleanFolder}/`)) {
          return false;
        }
      }
      if (cleanTag) {
        const hasTag = node.tags.some((t) => t.toLowerCase().includes(cleanTag));
        if (!hasTag) return false;
      }
      return true;
    });

    const visibleIds = new Set(filteredNodes.map((n) => n.id));
    const filteredEdges = activeSource.edges.filter(
      (e) => visibleIds.has(e.source) && visibleIds.has(e.target),
    );
    return { nodes: filteredNodes, edges: filteredEdges };
  }, [activeSource, folderFilter, tagFilter]);

  const selectedNode = useMemo(
    () =>
      selectedId
        ? filteredData.nodes.find((n) => n.id === selectedId) ?? null
        : null,
    [filteredData.nodes, selectedId],
  );

  // Mutable simulation state held cleanly in refs for zero React re-render overhead per frame
  const simRef = useRef<{
    nodes: SimNode[];
    edges: SimEdge[];
    adjacency: Map<string, Set<string>>;
    alpha: number;
    camX: number;
    camY: number;
    zoom: number;
    width: number;
    height: number;
    dragNode: SimNode | null;
    panStart: { x: number; y: number; camX: number; camY: number } | null;
    downClient: { x: number; y: number; nodeId: string | null } | null;
    movedDist: number;
  }>({
    nodes: [],
    edges: [],
    adjacency: new Map(),
    alpha: 1,
    camX: 0,
    camY: 0,
    zoom: 1,
    width: 640,
    height: 360,
    dragNode: null,
    panStart: null,
    downClient: null,
    movedDist: 0,
  });

  const hoveredIdRef = useRef<string | null>(null);
  hoveredIdRef.current = hoveredId;
  const selectedIdRef = useRef<string | null>(null);
  selectedIdRef.current = selectedNode?.id ?? null;
  const requestDrawRef = useRef<() => void>(() => {});

  const chooseSelectNode = useCallback(
    (node: ObsidianGraphNode | null) => {
      if (controlledSelectedId === undefined) {
        setInternalSelectedId(node?.id ?? null);
      }
      onSelectNode?.(node);
    },
    [controlledSelectedId, onSelectNode],
  );

  const fitViewToNodes = useCallback(() => {
    const sim = simRef.current;
    if (sim.nodes.length === 0) {
      sim.camX = 0;
      sim.camY = 0;
      sim.zoom = 1;
      setZoomPct(100);
      requestDrawRef.current();
      return;
    }

    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const n of sim.nodes) {
      if (n.x < minX) minX = n.x;
      if (n.x > maxX) maxX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.y > maxY) maxY = n.y;
    }
    const spanX = Math.max(80, maxX - minX + 64);
    const spanY = Math.max(80, maxY - minY + 64);
    const fitZoom = Math.min(
      1.65,
      Math.max(
        0.42,
        Math.min((sim.width - 48) / spanX, (sim.height - 48) / spanY),
      ),
    );
    sim.camX = -((minX + maxX) / 2) * fitZoom;
    sim.camY = -((minY + maxY) / 2) * fitZoom;
    sim.zoom = fitZoom;
    setZoomPct(Math.round(fitZoom * 100));
    requestDrawRef.current();
  }, []);

  // Build simulation nodes/edges whenever filteredData changes
  useEffect(() => {
    const sim = simRef.current;
    const prevById = new Map(sim.nodes.map((n) => [n.id, n]));
    const goldenAngle = 2.399963229728653;

    const simNodes: SimNode[] = filteredData.nodes.map((n, idx) => {
      const existing = prevById.get(n.id);
      if (existing) {
        return {
          ...n,
          x: existing.x,
          y: existing.y,
          vx: existing.vx,
          vy: existing.vy,
          radius: computeNodeRadius(n.degree),
          fx: null,
          fy: null,
        };
      }
      const dist = (compact ? 18 : 24) * Math.sqrt(idx + 1);
      const angle = idx * goldenAngle;
      return {
        ...n,
        x: Math.cos(angle) * dist,
        y: Math.sin(angle) * dist,
        vx: 0,
        vy: 0,
        radius: computeNodeRadius(n.degree),
        fx: null,
        fy: null,
      };
    });

    const nodeById = new Map(simNodes.map((n) => [n.id, n]));
    const simEdges: SimEdge[] = [];
    const adjacency = new Map<string, Set<string>>();

    for (const edge of filteredData.edges) {
      const src = nodeById.get(edge.source);
      const dst = nodeById.get(edge.target);
      if (!src || !dst) continue;
      simEdges.push({ source: src, target: dst, kind: edge.kind });
      if (!adjacency.has(src.id)) adjacency.set(src.id, new Set());
      if (!adjacency.has(dst.id)) adjacency.set(dst.id, new Set());
      adjacency.get(src.id)!.add(dst.id);
      adjacency.get(dst.id)!.add(src.id);
    }

    sim.nodes = simNodes;
    sim.edges = simEdges;
    sim.adjacency = adjacency;
    sim.alpha = 1;
    sim.camX = 0;
    sim.camY = 0;
    sim.zoom = compact ? 0.92 : 1;
    setZoomPct(Math.round(sim.zoom * 100));

    if (selectedIdRef.current && !nodeById.has(selectedIdRef.current)) {
      chooseSelectNode(null);
    }

    requestDrawRef.current();
  }, [chooseSelectNode, compact, filteredData]);

  // Main Canvas 2D Simulation & Render Loop
  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas || !activeSource) return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    let disposed = false;

    const syncCanvasSize = () => {
      const rect = container.getBoundingClientRect();
      const w = Math.max(240, Math.floor(rect.width));
      const h = Math.max(180, Math.floor(rect.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      simRef.current.width = w;
      simRef.current.height = h;
      requestDrawRef.current();
    };

    const stepPhysics = (tickAlpha: number) => {
      const sim = simRef.current;
      const nodes = sim.nodes;
      const edges = sim.edges;
      const count = nodes.length;
      if (count === 0) return;

      const repelStrength = compact ? 1450 : 2100;
      const springLen = compact ? 58 : 78;
      const springK = 0.055;
      const centerK = 0.017;

      // Pairwise node repulsion + mild folder cohesion
      for (let i = 0; i < count; i++) {
        const a = nodes[i];
        for (let j = i + 1; j < count; j++) {
          const b = nodes[j];
          let dx = b.x - a.x;
          let dy = b.y - a.y;
          let d2 = dx * dx + dy * dy;
          if (d2 < 1) {
            dx = (i % 2 === 0 ? 1 : -1) * 0.7;
            dy = (j % 2 === 0 ? 1 : -1) * 0.7;
            d2 = dx * dx + dy * dy;
          }
          const clampedD2 = Math.max(220, d2);
          const dist = Math.sqrt(clampedD2);
          const force = (repelStrength / clampedD2) * tickAlpha;
          const fx = (dx / dist) * force;
          const fy = (dy / dist) * force;
          a.vx -= fx;
          a.vy -= fy;
          b.vx += fx;
          b.vy += fy;

          if (a.folder && a.folder === b.folder && dist > springLen * 1.4) {
            const groupPull = 0.004 * tickAlpha;
            a.vx += dx * groupPull;
            a.vy += dy * groupPull;
            b.vx -= dx * groupPull;
            b.vy -= dy * groupPull;
          }
        }
      }

      // Edge spring attraction
      for (const edge of edges) {
        const { source: s, target: t } = edge;
        const dx = t.x - s.x;
        const dy = t.y - s.y;
        const dist = Math.max(1, Math.hypot(dx, dy));
        const targetDist =
          springLen + Math.min(28, (s.radius + t.radius) * 0.9);
        const displacement = dist - targetDist;
        const f = displacement * springK * tickAlpha;
        const fx = (dx / dist) * f;
        const fy = (dy / dist) * f;
        s.vx += fx;
        s.vy += fy;
        t.vx -= fx;
        t.vy -= fy;
      }

      // Center gravity + velocity damping integration
      const maxVel = compact ? 9 : 12;
      for (const n of nodes) {
        if (n.fx !== null && n.fy !== null) {
          n.x = n.fx;
          n.y = n.fy;
          n.vx = 0;
          n.vy = 0;
          continue;
        }
        n.vx += -n.x * centerK * tickAlpha;
        n.vy += -n.y * centerK * tickAlpha;
        n.vx *= 0.85;
        n.vy *= 0.85;

        const speed = Math.hypot(n.vx, n.vy);
        if (speed > maxVel) {
          n.vx = (n.vx / speed) * maxVel;
          n.vy = (n.vy / speed) * maxVel;
        }
        n.x += n.vx;
        n.y += n.vy;
      }
    };

    const drawScene = () => {
      const sim = simRef.current;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = sim.width;
      const h = sim.height;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const cx = w / 2 + sim.camX;
      const cy = h / 2 + sim.camY;
      const zoom = sim.zoom;

      // Subtle architectural coordinate dots
      const palette =
        GRAPH_PALETTES[themeVariantRef.current]?.[themeModeRef.current] ??
        GRAPH_PALETTES.smoked.light;
      const gridStep = Math.max(18, 28 * zoom);
      const offsetX = ((cx % gridStep) + gridStep) % gridStep;
      const offsetY = ((cy % gridStep) + gridStep) % gridStep;
      ctx.fillStyle = palette.gridDot;
      for (let gx = offsetX; gx < w; gx += gridStep) {
        for (let gy = offsetY; gy < h; gy += gridStep) {
          ctx.beginPath();
          ctx.arc(gx, gy, 0.9, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      const focusId = hoveredIdRef.current ?? selectedIdRef.current;
      const neighborSet = focusId ? sim.adjacency.get(focusId) : undefined;

      ctx.save();
      ctx.translate(cx, cy);
      ctx.scale(zoom, zoom);

      // 1. Render Edges
      for (const edge of sim.edges) {
        const isIncident =
          focusId !== null &&
          (edge.source.id === focusId || edge.target.id === focusId);
        const isDimmed = focusId !== null && !isIncident;

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(edge.source.x, edge.source.y);
        ctx.lineTo(edge.target.x, edge.target.y);
        if (edge.kind === "markdown") {
          ctx.setLineDash([4 / zoom, 3 / zoom]);
        }
        if (isIncident) {
          ctx.strokeStyle = palette.edgeActive;
          ctx.lineWidth = Math.max(1.2, 1.8 / Math.sqrt(zoom));
          ctx.shadowColor = palette.edgeShadow;
          ctx.shadowBlur = 7;
        } else if (isDimmed) {
          ctx.strokeStyle = palette.edgeDim;
          ctx.lineWidth = Math.max(0.7, 0.95 / Math.sqrt(zoom));
        } else {
          ctx.strokeStyle = palette.edgeNormal;
          ctx.lineWidth = Math.max(0.85, 1.1 / Math.sqrt(zoom));
        }
        ctx.stroke();
        ctx.restore();
      }

      // 2. Render Nodes
      for (const node of sim.nodes) {
        const isFocus = focusId === node.id;
        const isNeighbor = Boolean(neighborSet?.has(node.id));
        const isDimmed = focusId !== null && !isFocus && !isNeighbor;
        const isHubAccent =
          isFocus ||
          isNeighbor ||
          (!node.unresolved && (node.degree >= 3 || node.tags.length > 0));

        ctx.save();
        ctx.globalAlpha = isDimmed ? 0.25 : 1;

        if (isFocus) {
          ctx.beginPath();
          ctx.arc(node.x, node.y, node.radius + 5.5 / zoom, 0, Math.PI * 2);
          ctx.fillStyle = palette.focusHalo;
          ctx.fill();
        }

        ctx.beginPath();
        ctx.arc(node.x, node.y, node.radius, 0, Math.PI * 2);

        if (node.unresolved) {
          ctx.fillStyle = palette.unresolvedBg;
          ctx.fill();
          ctx.setLineDash([3 / zoom, 2.5 / zoom]);
          ctx.strokeStyle = isFocus
            ? palette.unresolvedFocusBorder
            : palette.unresolvedBorder;
          ctx.lineWidth = Math.max(1, 1.4 / Math.sqrt(zoom));
          ctx.stroke();
        } else {
          ctx.fillStyle = isHubAccent ? palette.hubNode : palette.regularNode;
          if (isFocus || isNeighbor) {
            ctx.shadowColor = palette.nodeShadow;
            ctx.shadowBlur = 8;
          }
          ctx.fill();

          ctx.shadowBlur = 0;
          ctx.strokeStyle = isFocus
            ? palette.nodeFocusStroke
            : palette.nodeStroke;
          ctx.lineWidth = isFocus
            ? Math.max(1.5, 2 / Math.sqrt(zoom))
            : Math.max(0.85, 1.15 / Math.sqrt(zoom));
          ctx.stroke();
        }
        ctx.restore();
      }

      // 3. Render Labels cleanly with smart zoom/focus reveal
      const baseFontSize = Math.max(9.5, Math.min(12, 11 / Math.sqrt(zoom)));
      ctx.font = `500 ${baseFontSize.toFixed(1)}px Inter, "Segoe UI", system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";

      for (const node of sim.nodes) {
        const isFocus = focusId === node.id;
        const isNeighbor = Boolean(neighborSet?.has(node.id));
        const isHub = !node.unresolved && node.degree >= 2;
        const zoomRevealAlpha = Math.max(0, Math.min(1, (zoom - 1.04) * 2.4));

        let labelAlpha = 0;
        if (isFocus || isNeighbor) {
          labelAlpha = 1;
        } else if (focusId !== null) {
          labelAlpha = isHub && zoom >= 0.9 ? 0.18 : 0;
        } else if (isHub) {
          labelAlpha = 0.88;
        } else {
          labelAlpha = zoomRevealAlpha * 0.82;
        }

        if (labelAlpha < 0.04) continue;

        const labelText =
          node.title.length > 26
            ? `${node.title.slice(0, 24)}…`
            : node.title;
        const labelY = node.y + node.radius + 4 / zoom;

        ctx.save();
        ctx.globalAlpha = labelAlpha;

        if (isFocus || isNeighbor) {
          const metrics = ctx.measureText(labelText);
          const padX = 5 / zoom;
          const padY = 2.5 / zoom;
          const boxW = metrics.width + padX * 2;
          const boxH = baseFontSize + padY * 2;
          const bx = node.x - boxW / 2;
          const by = labelY - padY;
          ctx.fillStyle = palette.labelBg;
          ctx.strokeStyle = palette.labelBorder;
          ctx.lineWidth = 0.9 / zoom;
          ctx.beginPath();
          ctx.roundRect(bx, by, boxW, boxH, 5 / zoom);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = palette.labelFocusText;
        } else {
          ctx.fillStyle = node.unresolved
            ? palette.labelUnresolved
            : palette.labelText;
        }

        ctx.fillText(labelText, node.x, labelY);
        ctx.restore();
      }

      ctx.restore();
    };

    const scheduleTick = () => {
      if (disposed || rafId !== 0) return;
      rafId = window.requestAnimationFrame(loop);
    };

    const loop = () => {
      rafId = 0;
      if (disposed) return;

      const sim = simRef.current;
      if (!reducedMotion && (sim.alpha > 0.004 || sim.dragNode !== null)) {
        stepPhysics(Math.max(0.08, sim.alpha));
        if (sim.dragNode === null) {
          sim.alpha *= 0.986;
        }
        drawScene();
        scheduleTick();
      } else {
        drawScene();
      }
    };

    requestDrawRef.current = () => {
      drawScene();
      if (!reducedMotion && (simRef.current.alpha > 0.004 || simRef.current.dragNode !== null)) {
        scheduleTick();
      }
    };

    syncCanvasSize();

    if (reducedMotion && simRef.current.nodes.length > 0) {
      for (let i = 0; i < 140; i++) {
        stepPhysics(Math.max(0.08, 1 - i / 145));
      }
      simRef.current.alpha = 0;
      drawScene();
    } else {
      scheduleTick();
    }

    const ro = new ResizeObserver(() => {
      syncCanvasSize();
    });
    ro.observe(container);

    return () => {
      disposed = true;
      if (rafId !== 0) window.cancelAnimationFrame(rafId);
      ro.disconnect();
      requestDrawRef.current = () => {};
    };
  }, [activeSource, compact, reducedMotion]);

  useEffect(() => {
    requestDrawRef.current();
  }, [themeMode]);

  // Attach non-passive wheel listener for smooth zoom toward pointer
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !activeSource) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      const sim = simRef.current;
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      const cx = sim.width / 2 + sim.camX;
      const cy = sim.height / 2 + sim.camY;
      const worldX = (mx - cx) / sim.zoom;
      const worldY = (my - cy) / sim.zoom;

      const factor = e.deltaY < 0 ? 1.11 : 0.9;
      const nextZoom = Math.min(2.8, Math.max(0.35, sim.zoom * factor));

      sim.zoom = nextZoom;
      sim.camX = mx - sim.width / 2 - worldX * nextZoom;
      sim.camY = my - sim.height / 2 - worldY * nextZoom;
      setZoomPct(Math.round(nextZoom * 100));
      requestDrawRef.current();
    };

    canvas.addEventListener("wheel", handleWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", handleWheel);
  }, [activeSource]);

  const hitTestNode = (clientX: number, clientY: number): SimNode | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const sim = simRef.current;
    const rect = canvas.getBoundingClientRect();
    const px = clientX - rect.left;
    const py = clientY - rect.top;
    const wx = (px - (sim.width / 2 + sim.camX)) / sim.zoom;
    const wy = (py - (sim.height / 2 + sim.camY)) / sim.zoom;
    const extraHit = 6 / sim.zoom;

    for (let i = sim.nodes.length - 1; i >= 0; i--) {
      const n = sim.nodes[i];
      if (Math.hypot(wx - n.x, wy - n.y) <= n.radius + extraHit) {
        return n;
      }
    }
    return null;
  };

  const handlePointerDown = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    const sim = simRef.current;
    const hit = hitTestNode(e.clientX, e.clientY);
    sim.downClient = { x: e.clientX, y: e.clientY, nodeId: hit?.id ?? null };
    sim.movedDist = 0;
    e.currentTarget.setPointerCapture(e.pointerId);

    if (hit) {
      sim.dragNode = hit;
      hit.fx = hit.x;
      hit.fy = hit.y;
      if (!reducedMotion) {
        sim.alpha = Math.max(sim.alpha, 0.48);
      }
      setIsDraggingNode(true);
      requestDrawRef.current();
    } else {
      sim.panStart = {
        x: e.clientX,
        y: e.clientY,
        camX: sim.camX,
        camY: sim.camY,
      };
      setIsPanningCanvas(true);
    }
  };

  const handlePointerMove = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    const sim = simRef.current;
    const canvas = canvasRef.current;
    if (!canvas) return;

    if (sim.downClient) {
      sim.movedDist = Math.max(
        sim.movedDist,
        Math.hypot(e.clientX - sim.downClient.x, e.clientY - sim.downClient.y),
      );
    }

    if (sim.dragNode) {
      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;
      sim.dragNode.fx = (px - (sim.width / 2 + sim.camX)) / sim.zoom;
      sim.dragNode.fy = (py - (sim.height / 2 + sim.camY)) / sim.zoom;
      sim.dragNode.x = sim.dragNode.fx;
      sim.dragNode.y = sim.dragNode.fy;
      if (!reducedMotion) {
        sim.alpha = Math.max(sim.alpha, 0.35);
      }
      requestDrawRef.current();
      return;
    }

    if (sim.panStart) {
      sim.camX = sim.panStart.camX + (e.clientX - sim.panStart.x);
      sim.camY = sim.panStart.camY + (e.clientY - sim.panStart.y);
      requestDrawRef.current();
      return;
    }

    const hit = hitTestNode(e.clientX, e.clientY);
    const nextHoverId = hit?.id ?? null;
    if (nextHoverId !== hoveredId) {
      setHoveredId(nextHoverId);
      hoveredIdRef.current = nextHoverId;
      requestDrawRef.current();
    }
  };

  const handlePointerUp = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    const sim = simRef.current;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    const wasClick = sim.movedDist < 5;
    const clickedNodeId = sim.downClient?.nodeId ?? null;

    if (sim.dragNode) {
      sim.dragNode.fx = null;
      sim.dragNode.fy = null;
      sim.dragNode = null;
      setIsDraggingNode(false);
    }
    if (sim.panStart) {
      sim.panStart = null;
      setIsPanningCanvas(false);
    }
    sim.downClient = null;

    if (wasClick) {
      if (clickedNodeId) {
        const found =
          filteredData.nodes.find((n) => n.id === clickedNodeId) ?? null;
        chooseSelectNode(
          selectedNode?.id === clickedNodeId ? null : found,
        );
      } else {
        chooseSelectNode(null);
      }
      requestDrawRef.current();
    }
  };

  const adjustZoom = (factor: number) => {
    const sim = simRef.current;
    const next = Math.min(2.8, Math.max(0.35, sim.zoom * factor));
    sim.zoom = next;
    setZoomPct(Math.round(next * 100));
    requestDrawRef.current();
  };

  // Empty Vault State (when Vault not configured or has 0 notes, unless Demo Graph toggled)
  if (!activeSource) {
    return (
      <div
        className={`relative flex flex-col items-center justify-center overflow-hidden rounded-[20px] border border-[#604430]/20 bg-[rgba(248,243,237,0.52)] px-6 py-8 text-center ${
          compact ? "min-h-[250px]" : "min-h-[420px]"
        } ${className}`}
      >
        <div className="inline-flex h-11 w-11 items-center justify-center rounded-2xl border border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] text-[#7C3B1A]">
          {isLoading ? (
            <Compass className="h-5 w-5 animate-spin" />
          ) : (
            <Sparkles className="h-5 w-5" />
          )}
        </div>
        <h4 className="mt-3 text-sm font-semibold text-hub-text">
          {isLoading
            ? "Загрузка графа связей Obsidian…"
            : "Хранилище Obsidian ещё не подключено"}
        </h4>
        <p className="mt-1 max-w-md text-xs leading-relaxed text-hub-textSecondary">
          Укажите локальную папку Vault в разделе «Память», чтобы увидеть карту
          заметок, wikilinks и перекрёстных ссылок.
        </p>

        {!isLoading && (
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5">
            {onConfigureVault && (
              <button
                type="button"
                onClick={onConfigureVault}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs"
              >
                <Folder className="h-3.5 w-3.5" />
                <span>Указать Vault</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setDemoMode(true)}
              className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-medium text-hub-text"
            >
              <Sparkles className="h-3.5 w-3.5 text-[#7C3B1A]" />
              <span>Показать демо-граф</span>
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className={`relative overflow-hidden rounded-[20px] border border-[#604430]/20 bg-[rgba(250,245,239,0.45)] ${
        compact ? "min-h-[250px]" : "min-h-[420px]"
      } ${className}`}
    >
      <canvas
        ref={canvasRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onPointerLeave={() => {
          if (!isDraggingNode && !isPanningCanvas && hoveredId !== null) {
            setHoveredId(null);
            hoveredIdRef.current = null;
            requestDrawRef.current();
          }
        }}
        className={`block h-full w-full touch-none select-none ${
          isDraggingNode || isPanningCanvas
            ? "cursor-grabbing"
            : hoveredId
              ? "cursor-pointer"
              : "cursor-grab"
        }`}
      />

      {/* Demo Banner Chip when viewing sample graph */}
      {isShowingDemo && (
        <div className="pointer-events-auto absolute left-3 top-3 z-10 flex items-center gap-2 rounded-full border border-[#9E522A]/35 bg-[rgba(253,249,244,0.92)] px-3 py-1 text-[11px] text-hub-text shadow-sm backdrop-blur-md">
          <span className="font-medium text-[#7C3B1A]">Демо-граф</span>
          <span className="hidden text-hub-textMuted sm:inline">
            · подключите Vault для реальных заметок
          </span>
          <button
            type="button"
            onClick={() => setDemoMode(false)}
            aria-label="Выйти из демо-графа"
            className="rounded-full p-0.5 text-hub-textMuted hover:bg-[#604430]/10 hover:text-hub-text"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      )}

      {/* Top-Right Compact Zoom & Reset Pill Controls */}
      <div className="glass-segmented absolute right-3 top-3 z-10 flex items-center gap-0.5 rounded-full p-1 text-hub-text shadow-sm">
        <button
          type="button"
          onClick={() => adjustZoom(1.18)}
          title="Приблизить"
          aria-label="Приблизить граф"
          className="tactile-btn rounded-full p-1.5 text-hub-textSecondary hover:bg-white/75 hover:text-hub-text"
        >
          <Plus className="h-3.5 w-3.5" />
        </button>
        <span className="tabular-nums min-w-[38px] text-center text-[10px] font-semibold text-hub-textSecondary">
          {zoomPct}%
        </span>
        <button
          type="button"
          onClick={() => adjustZoom(0.84)}
          title="Отдалить"
          aria-label="Отдалить граф"
          className="tactile-btn rounded-full p-1.5 text-hub-textSecondary hover:bg-white/75 hover:text-hub-text"
        >
          <Minus className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          onClick={fitViewToNodes}
          title="Сброс вида"
          aria-label="Сброс вида графа"
          className="tactile-btn inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10px] font-medium text-hub-textSecondary hover:bg-white/75 hover:text-hub-text"
        >
          <Maximize2 className="h-3 w-3" />
          <span className="hidden sm:inline">Сброс вида</span>
        </button>
      </div>

      {/* Filtered Empty Hint */}
      {filteredData.nodes.length === 0 && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4 text-center text-xs text-hub-textMuted">
          Нет заметок под выбранные фильтры папки/тега.
        </div>
      )}

      {/* Bottom-Left Compact Frosted Node Inspector */}
      {showInspectorCard && selectedNode && (
        <div className="glass-model-popover absolute bottom-3 left-3 z-20 w-[min(320px,calc(100%-24px))] rounded-[20px] p-3.5 text-xs text-hub-text">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <BookOpen className="h-3.5 w-3.5 shrink-0 text-[#7C3B1A]" />
                <span className="truncate font-semibold text-hub-text">
                  {selectedNode.title}
                </span>
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-hub-textMuted">
                <span>
                  {selectedNode.folder ? `Папка: ${selectedNode.folder}` : "Корень Vault"}
                </span>
                <span className="tabular-nums">
                  · связей: {selectedNode.degree}
                </span>
                {selectedNode.unresolved && (
                  <span className="rounded-full border border-dashed border-[#9E522A]/50 px-1.5 py-0.5 text-[#7C3B1A]">
                    не создана
                  </span>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={() => chooseSelectNode(null)}
              aria-label="Закрыть карточку узла"
              className="rounded-full p-1 text-hub-textMuted hover:bg-[#604430]/10 hover:text-hub-text"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {selectedNode.tags.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {selectedNode.tags.slice(0, 6).map((tag) => (
                <span
                  key={tag}
                  className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[10px] font-medium text-[#7C3B1A]"
                >
                  #{tag}
                </span>
              ))}
            </div>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-2">
            {selectedNode.unresolved && onCreateNote ? (
              <button
                type="button"
                disabled={isShowingDemo}
                title={
                  isShowingDemo
                    ? "Подключите Vault для создания заметок"
                    : `Создать заметку ${selectedNode.path}`
                }
                onClick={() => onCreateNote(selectedNode.path, selectedNode.title)}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Plus className="h-3 w-3" />
                <span>Создать заметку</span>
              </button>
            ) : (
              <>
                {onOpenNote && (
                  <button
                    type="button"
                    disabled={selectedNode.unresolved || isShowingDemo}
                    title={
                      selectedNode.unresolved
                        ? "Файл заметки ещё не создан"
                        : isShowingDemo
                          ? "Подключите Vault для чтения заметок"
                          : "Открыть заметку в Памяти"
                    }
                    onClick={() =>
                      onOpenNote(selectedNode.path, selectedNode.title)
                    }
                    className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <BookOpen className="h-3 w-3" />
                    <span>Просмотр</span>
                  </button>
                )}
                {onEditNote && (
                  <button
                    type="button"
                    disabled={selectedNode.unresolved || isShowingDemo}
                    title={
                      isShowingDemo
                        ? "Подключите Vault для редактирования заметок"
                        : "Открыть заметку в режиме редактирования"
                    }
                    onClick={() =>
                      onEditNote(selectedNode.path, selectedNode.title)
                    }
                    className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium text-[#7C3B1A] disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <Pencil className="h-3 w-3 text-[#8C4A28]" />
                    <span>Редактировать</span>
                  </button>
                )}
              </>
            )}
            {onSendToChat && (
              <button
                type="button"
                disabled={selectedNode.unresolved}
                onClick={() =>
                  onSendToChat(selectedNode.path, selectedNode.title)
                }
                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-medium text-hub-text disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Send className="h-3 w-3 text-[#7C3B1A]" />
                <span>В чат</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
