// A readable subset of a large exposure graph (IRF: 737 nodes, 1.376 edges).
import type { Exposure, ExposureGraph as Graph } from "@/lib/data";

/** Above this many nodes the graph opens as a summary; the full graph is one click away. */
export const SUMMARY_NODE_LIMIT = 60;
/** The summary explains this many of the largest exposures. */
export const SUMMARY_TOP = 25;

/**
 * The nodes on the stored paths of the `top` largest exposures, with the edges between them.
 * Every node kept is on a path from the root, so the summary is still a tree that explains where
 * each large exposure comes from; nothing is merged or recomputed.
 */
export function summarizeGraph(graph: Graph, exposures: Exposure[], top: number): Graph {
  const keep = new Set<string>();
  const largest = [...exposures].sort((a, b) => Math.abs(b.weight) - Math.abs(a.weight)).slice(0, top);
  for (const item of largest) {
    for (const path of item.paths) for (const key of path.path) keep.add(key);
    keep.add(item.key);
  }
  const nodes = graph.nodes.filter((node) => keep.has(node.key));
  const kept = new Set(nodes.map((node) => node.key));
  const edges = graph.edges.filter((edge) => kept.has(edge.source) && kept.has(edge.target));
  return { ...graph, nodes, edges };
}
