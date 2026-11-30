"use client";

// Exposure graph with vis-network 9.1.9, standalone build (SPEC-0004, REQ-35). This module is
// loaded only in the browser (next/dynamic with ssr: false in ExposureExplorer).
import { useEffect, useRef } from "react";
import { DataSet, Network, type Edge, type Node, type Options } from "vis-network/standalone/esm/vis-network";

import type { Exposure, ExposureGraph as Graph } from "@/lib/api/provisional";
import { formatPercent } from "@/lib/format";

type Style = { background: string; border: string; dashed: boolean; font: string };

const STYLES = {
  root: { background: "#1d4ed8", border: "#1e3a8a", dashed: false, font: "#ffffff" },
  fund: { background: "#bfdbfe", border: "#1d4ed8", dashed: false, font: "#172554" },
  leaf: { background: "#e4e4e7", border: "#71717a", dashed: false, font: "#18181b" },
  unresolved: { background: "#fed7aa", border: "#ea580c", dashed: true, font: "#431407" },
  cutOff: { background: "#f4f4f5", border: "#71717a", dashed: true, font: "#3f3f46" },
} satisfies Record<string, Style>;

function nodeStyle(kind: "fund" | "leaf", unresolved: boolean, exposure: Exposure | undefined, isRoot: boolean): Style {
  // The kind of the matching exposure decides unresolved and cut-off funds.
  if (exposure?.kind === "unresolved" || unresolved) return STYLES.unresolved;
  if (exposure?.kind === "cut_off") return STYLES.cutOff;
  if (kind === "fund") return isRoot ? STYLES.root : STYLES.fund;
  return STYLES.leaf;
}

/** The largest number of nodes on one level (breadth-first from the roots). */
function widestLevel(graph: Graph): number {
  const children = new Map<string, string[]>();
  const targets = new Set<string>();
  for (const edge of graph.edges) {
    children.set(edge.source, [...(children.get(edge.source) ?? []), edge.target]);
    targets.add(edge.target);
  }
  const level = new Map<string, number>();
  const queue = graph.nodes.filter((node) => !targets.has(node.key)).map((node) => node.key);
  for (const key of queue) level.set(key, 0);
  while (queue.length > 0) {
    const key = queue.shift()!;
    for (const child of children.get(key) ?? []) {
      if (level.has(child)) continue;
      level.set(child, level.get(key)! + 1);
      queue.push(child);
    }
  }
  const counts = new Map<number, number>();
  for (const value of level.values()) counts.set(value, (counts.get(value) ?? 0) + 1);
  return Math.max(1, ...counts.values());
}

/** A wide, shallow tree reads better from left to right, with one row for each node. */
export function graphLayout(graph: Graph): { direction: "UD" | "LR"; height: number; nodeSpacing: number } {
  const widest = widestLevel(graph);
  if (widest <= 8) return { direction: "UD", height: 520, nodeSpacing: 170 };
  const nodeSpacing = widest > 40 ? 30 : 38;
  return { direction: "LR", height: Math.min(900, Math.max(520, widest * nodeSpacing + 60)), nodeSpacing };
}

/** The graph box fits the viewport: it is at most this tall, and at least GRAPH_MIN_HEIGHT. */
export const GRAPH_MAX_HEIGHT = "70vh";
export const GRAPH_MIN_HEIGHT = 320;

function shortLabel(label: string): string {
  return label.length > 28 ? `${label.slice(0, 27)}…` : label;
}

export function ExposureGraph({
  graph,
  exposures,
  selected,
  onSelect,
}: {
  graph: Graph;
  exposures: Exposure[];
  selected: string | null;
  onSelect: (key: string | null) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const network = useRef<Network | null>(null);
  const onSelectRef = useRef(onSelect);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    if (!container.current) return;
    const byKey = new Map(exposures.map((item) => [item.key, item]));
    // The root is the fund node that no edge points to.
    const targets = new Set(graph.edges.map((edge) => edge.target));

    const nodes = new DataSet<Node>(
      graph.nodes.map((node) => {
        const isRoot = node.kind === "fund" && !targets.has(node.key);
        const style = nodeStyle(node.kind, node.unresolved, byKey.get(node.key), isRoot);
        return {
          id: node.key,
          label: shortLabel(node.label),
          shape: node.kind === "fund" ? "box" : "ellipse",
          borderWidth: 2,
          borderWidthSelected: 4,
          shapeProperties: { borderDashes: style.dashed ? [6, 4] : false },
          color: {
            background: style.background,
            border: style.border,
            highlight: { background: "#fde68a", border: "#b45309" },
            hover: { background: style.background, border: "#0f172a" },
          },
          font: { color: style.font, size: 14 },
        };
      }),
    );
    const edges = new DataSet<Edge>(
      graph.edges.map((edge, index) => ({
        id: `${index}:${edge.source}>${edge.target}`,
        from: edge.source,
        to: edge.target,
        label: formatPercent(edge.weight),
        arrows: "to",
      })),
    );

    const large = graph.nodes.length > 60;
    const layout = graphLayout(graph);
    const options: Options = {
      autoResize: true,
      layout: {
        hierarchical: {
          enabled: true,
          direction: layout.direction,
          sortMethod: "directed",
          shakeTowards: "roots",
          levelSeparation: layout.direction === "LR" ? 300 : 130,
          nodeSpacing: layout.nodeSpacing,
          treeSpacing: 180,
        },
      },
      // Hierarchical positions without a physics simulation: no freeze with 100 nodes.
      physics: { enabled: false },
      interaction: {
        hover: !large,
        dragNodes: true,
        dragView: true,
        zoomView: true,
        navigationButtons: false,
        keyboard: false,
        multiselect: false,
      },
      edges: {
        color: { color: "#94a3b8", highlight: "#b45309", hover: "#475569" },
        font: { size: 11, color: "#334155", strokeWidth: 3, strokeColor: "#ffffff", align: "horizontal" },
        // Straight edges in a wide tree: the labels then spread out along the fan.
        smooth:
          large || layout.direction === "LR"
            ? false
            : { enabled: true, type: "cubicBezier", forceDirection: "vertical", roundness: 0.4 },
        arrows: { to: { enabled: true, scaleFactor: 0.6 } },
        selectionWidth: 2,
      },
      nodes: { margin: { top: 6, right: 8, bottom: 6, left: 8 } },
    };

    const instance = new Network(container.current, { nodes, edges }, options);
    instance.on("click", (params: { nodes?: (string | number)[] }) => {
      const key = params.nodes?.[0];
      if (key !== undefined) onSelectRef.current(String(key));
    });
    instance.once("afterDrawing", () => instance.fit({ animation: false }));
    network.current = instance;
    return () => {
      instance.destroy();
      network.current = null;
    };
  }, [graph, exposures]);

  // A plain wheel or two-finger scroll moves the page, not the graph. vis-network zooms on every
  // wheel event on its canvas, so a capture listener on the container stops it before it gets
  // there. Zooming stays on a pinch (the browser sends it as a wheel event with ctrlKey) and on
  // Ctrl/⌘ + wheel. Safari sends a trackpad pinch as gesture events instead, handled below.
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    let gesturing = false;
    let startScale = 1;

    const onWheel = (event: WheelEvent) => {
      if (gesturing || !(event.ctrlKey || event.metaKey)) event.stopPropagation();
    };
    type GestureEvent = UIEvent & { scale: number; clientX: number; clientY: number };
    const onGestureStart = (event: Event) => {
      event.preventDefault();
      gesturing = true;
      startScale = network.current?.getScale() ?? 1;
    };
    const onGestureChange = (event: Event) => {
      event.preventDefault();
      const instance = network.current;
      if (!instance) return;
      const scale = Math.min(10, Math.max(0.02, startScale * (event as GestureEvent).scale));
      instance.moveTo({ scale, animation: false });
    };
    const onGestureEnd = (event: Event) => {
      event.preventDefault();
      gesturing = false;
    };

    element.addEventListener("wheel", onWheel, { capture: true });
    element.addEventListener("gesturestart", onGestureStart);
    element.addEventListener("gesturechange", onGestureChange);
    element.addEventListener("gestureend", onGestureEnd);
    return () => {
      element.removeEventListener("wheel", onWheel, { capture: true });
      element.removeEventListener("gesturestart", onGestureStart);
      element.removeEventListener("gesturechange", onGestureChange);
      element.removeEventListener("gestureend", onGestureEnd);
    };
  }, []);

  useEffect(() => {
    const instance = network.current;
    if (!instance) return;
    if (selected && graph.nodes.some((node) => node.key === selected)) {
      instance.selectNodes([selected], true);
    } else {
      instance.unselectAll();
    }
  }, [selected, graph]);

  // The layout height is an upper bound: the graph never gets taller than most of the viewport.
  const height = graphLayout(graph).height;
  return (
    <div className="relative">
      <div
        ref={container}
        style={{ height: `min(${height}px, ${GRAPH_MAX_HEIGHT})`, minHeight: GRAPH_MIN_HEIGHT }}
        className="w-full rounded-lg border border-zinc-200 bg-white"
        role="img"
        aria-label={`Maruziyet grafı: ${graph.nodes.length} düğüm, ${graph.edges.length} kenar`}
      />
      <button
        type="button"
        onClick={() => network.current?.fit({ animation: { duration: 300, easingFunction: "easeInOutQuad" } })}
        className="absolute right-2 top-2 rounded-md border border-zinc-300 bg-white/90 px-2 py-1 text-xs hover:bg-zinc-100"
      >
        Sığdır
      </button>
      <p className="mt-1 text-xs text-zinc-500">Yakınlaştırmak için iki parmakla sıkıştırın veya ⌘/Ctrl ile kaydırın.</p>
    </div>
  );
}
