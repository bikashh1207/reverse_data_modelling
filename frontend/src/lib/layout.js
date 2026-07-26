/**
 * Node placement, via dagre.
 *
 * React Flow does no layout of its own — it renders nodes wherever you put
 * them. An ER diagram laid out by insertion order is unreadable, so the
 * positions are computed here before the graph is handed over.
 */
import dagre from '@dagrejs/dagre'

import { VISIBLE_ROWS } from './modelGraph.js'

export const NODE_WIDTH = 240
const HEADER_HEIGHT = 46
const ROW_HEIGHT = 22
const FOOTER_HEIGHT = 10

/** A node's height follows from how many rows it draws, not from a guess. */
export function nodeHeight(node) {
  const rows = Math.min(node.rows?.length || 0, VISIBLE_ROWS)
  const overflow = (node.rows?.length || 0) > VISIBLE_ROWS ? ROW_HEIGHT : 0
  return HEADER_HEIGHT + rows * ROW_HEIGHT + overflow + FOOTER_HEIGHT
}

export function layoutGraph(nodes, edges, direction = 'LR') {
  const graph = new dagre.graphlib.Graph()
  graph.setDefaultEdgeLabel(() => ({}))
  graph.setGraph({
    rankdir: direction,
    // Generous separation: crossing edges cost more legibility than whitespace.
    nodesep: direction === 'LR' ? 40 : 60,
    ranksep: direction === 'LR' ? 120 : 90,
    marginx: 20,
    marginy: 20,
  })

  nodes.forEach((node) => {
    graph.setNode(node.id, { width: NODE_WIDTH, height: nodeHeight(node) })
  })
  edges.forEach((edge) => {
    // A self-reference has nothing to rank against and makes dagre unhappy.
    if (edge.source !== edge.target) graph.setEdge(edge.source, edge.target)
  })

  dagre.layout(graph)

  return nodes.map((node) => {
    const placed = graph.node(node.id)
    return {
      ...node,
      // dagre reports centres; React Flow positions by top-left corner.
      position: placed
        ? { x: placed.x - placed.width / 2, y: placed.y - placed.height / 2 }
        : { x: 0, y: 0 },
    }
  })
}
