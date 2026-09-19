/**
 * Deterministic layered layout for the cascade graph.
 *
 * Pure and total: no traversal, no randomness, no DOM measurement. Nodes are
 * placed by column, so the layout CANNOT loop — including on a malformed edge
 * set that contains a cycle (a backwards edge is simply drawn as a backwards
 * line). `detectCycles` exists to report such a payload explicitly rather than
 * silently drawing a misleading direction.
 *
 * Presentation only: the semantic meaning of every node and edge lives in
 * `cascadeGraph.ts` and comes from the API. Nothing here decides anything
 * clinical.
 */
import { truncateLabel } from './cascadeGraph'
import type { CascadeEdge, CascadeGraphModel, CascadeNode, CascadeStatus } from './cascadeGraph'

export interface LayoutNode {
  readonly id: string
  readonly kind: CascadeNode['kind']
  readonly status: CascadeStatus
  readonly x: number
  readonly y: number
  readonly width: number
  readonly height: number
  /** Truncated for SVG display; the full label is always in the accessible list. */
  readonly displayLabel: string
  readonly fullLabel: string
  readonly sublabel: string
  readonly statusLabel: string
  readonly fullText: string
}

export interface LayoutEdge {
  readonly id: string
  readonly kind: CascadeEdge['kind']
  readonly from: string
  readonly to: string
  readonly status: CascadeStatus
  readonly x1: number
  readonly y1: number
  readonly x2: number
  readonly y2: number
  readonly labelX: number
  readonly labelY: number
  readonly label: string
  readonly textAnchor: 'start' | 'middle'
  readonly interactionId: string | null
}

export interface LayoutColumn {
  readonly key: string
  readonly label: string
  readonly x: number
  readonly width: number
}

export interface GraphLayout {
  readonly width: number
  readonly height: number
  readonly columns: readonly LayoutColumn[]
  readonly nodes: readonly LayoutNode[]
  readonly edges: readonly LayoutEdge[]
}

const PAD = 12
const HEADER_H = 30
const ROW_H = 62
const NODE_H = 48
const BASELINE_EXTRA = 104

const COL_MED = { x: PAD, width: 180 }
const COL_ENZYME = { x: 262, width: 140 }
const COL_EFFECTIVE = { x: 472, width: 200 }
const COL_RECOMMENDATION = { x: 742, width: 210 }

const WIDTH = COL_RECOMMENDATION.x + COL_RECOMMENDATION.width + PAD

const STAGE_LABELS = {
  medication: 'Active medications (perpetrators)',
  enzyme: 'Enzyme / gene',
  effective_phenotype: 'Effective phenotype',
  recommendation: 'Recommendation consequence',
} as const

const LABEL_MAX: Record<CascadeNode['kind'], number> = {
  medication: 24,
  enzyme: 18,
  effective_phenotype: 26,
  recommendation: 27,
  genetic_phenotype: 18,
}

export function layoutCascade(model: CascadeGraphModel, statusLabels: Record<CascadeStatus, string>): GraphLayout {
  const medications = model.nodes.filter((node) => node.kind === 'medication')
  const enzyme = model.nodes.find((node) => node.kind === 'enzyme')
  const genetic = model.nodes.find((node) => node.kind === 'genetic_phenotype')
  const effective = model.nodes.find((node) => node.kind === 'effective_phenotype')
  const recommendation = model.nodes.find((node) => node.kind === 'recommendation')

  const rows = Math.max(1, medications.length)
  const height = HEADER_H + rows * ROW_H + BASELINE_EXTRA
  const axisCenterY = HEADER_H + (rows * ROW_H) / 2

  const placed = new Map<string, LayoutNode>()

  const place = (
    node: CascadeNode,
    x: number,
    y: number,
    width: number,
  ): LayoutNode => {
    const layoutNode: LayoutNode = {
      id: node.id,
      kind: node.kind,
      status: node.status,
      x,
      y,
      width,
      height: NODE_H,
      displayLabel: truncateLabel(node.label, LABEL_MAX[node.kind]),
      fullLabel: node.label,
      sublabel: node.sublabel,
      statusLabel: statusLabels[node.status],
      fullText: `${node.label} — ${node.sublabel} — status: ${statusLabels[node.status]}`,
    }
    placed.set(node.id, layoutNode)
    return layoutNode
  }

  medications.forEach((node, index) => {
    const y = HEADER_H + index * ROW_H + (ROW_H - NODE_H) / 2
    place(node, COL_MED.x, y, COL_MED.width)
  })

  if (enzyme) place(enzyme, COL_ENZYME.x, axisCenterY - NODE_H / 2, COL_ENZYME.width)
  if (effective) {
    place(effective, COL_EFFECTIVE.x, axisCenterY - NODE_H / 2, COL_EFFECTIVE.width)
  }
  if (recommendation) {
    place(recommendation, COL_RECOMMENDATION.x, axisCenterY - NODE_H / 2, COL_RECOMMENDATION.width)
  }
  if (genetic) {
    place(genetic, COL_ENZYME.x, height - NODE_H - 16, COL_ENZYME.width)
  }

  const edges: LayoutEdge[] = []
  for (const edge of model.edges) {
    const from = placed.get(edge.from)
    const to = placed.get(edge.to)
    // Every node is placed, so this cannot normally happen. If a future node
    // kind is added without a placement rule, the edge is skipped rather than
    // rendered with NaN coordinates.
    if (!from || !to) continue

    if (edge.kind === 'interaction') {
      const x1 = from.x + from.width
      const y1 = from.y + from.height / 2
      const x2 = to.x
      const y2 = to.y + to.height / 2
      edges.push({
        id: edge.id,
        kind: edge.kind,
        from: edge.from,
        to: edge.to,
        status: edge.status,
        x1,
        y1,
        x2,
        y2,
        labelX: x1 + 6,
        labelY: (y1 + y2) / 2,
        label: edge.label,
        textAnchor: 'start',
        interactionId: edge.interactionId,
      })
      continue
    }

    if (edge.kind === 'baseline') {
      const cx = from.x + from.width / 2
      edges.push({
        id: edge.id,
        kind: edge.kind,
        from: edge.from,
        to: edge.to,
        status: edge.status,
        x1: cx,
        y1: from.y,
        x2: cx,
        y2: to.y + to.height,
        labelX: cx + 8,
        labelY: (from.y + to.y + to.height) / 2,
        label: edge.label,
        textAnchor: 'start',
        interactionId: null,
      })
      continue
    }

    // transformation / consequence: left-to-right along the axis
    const x1 = from.x + from.width
    const x2 = to.x
    const y = from.y + from.height / 2
    edges.push({
      id: edge.id,
      kind: edge.kind,
      from: edge.from,
      to: edge.to,
      status: edge.status,
      x1,
      y1: y,
      x2,
      y2: y,
      labelX: (x1 + x2) / 2,
      labelY: y - 8,
      label: edge.label,
      textAnchor: 'middle',
      interactionId: null,
    })
  }

  return {
    width: WIDTH,
    height,
    columns: [
      { key: 'medication', label: STAGE_LABELS.medication, x: COL_MED.x, width: COL_MED.width },
      { key: 'enzyme', label: STAGE_LABELS.enzyme, x: COL_ENZYME.x, width: COL_ENZYME.width },
      {
        key: 'effective_phenotype',
        label: STAGE_LABELS.effective_phenotype,
        x: COL_EFFECTIVE.x,
        width: COL_EFFECTIVE.width,
      },
      {
        key: 'recommendation',
        label: STAGE_LABELS.recommendation,
        x: COL_RECOMMENDATION.x,
        width: COL_RECOMMENDATION.width,
      },
    ],
    nodes: [...placed.values()],
    edges,
  }
}

/**
 * Report directed cycles among the given edges.
 *
 * The layered model cannot produce a cycle (interaction edges always point from
 * a medication column to the enzyme column, and the axis edges only move right),
 * but the check is run anyway so a malformed payload is DISCLOSED instead of
 * silently drawn as if the direction were meaningful.
 */
export function detectCycles(edges: readonly CascadeEdge[]): readonly string[] {
  const adjacency = new Map<string, CascadeEdge[]>()
  for (const edge of edges) {
    const list = adjacency.get(edge.from)
    if (list) list.push(edge)
    else adjacency.set(edge.from, [edge])
  }

  const visiting = new Set<string>()
  const done = new Set<string>()
  const cyclic: string[] = []

  const visit = (node: string): void => {
    if (done.has(node)) return
    if (visiting.has(node)) return
    visiting.add(node)
    for (const edge of adjacency.get(node) ?? []) {
      if (visiting.has(edge.to)) cyclic.push(edge.id)
      else visit(edge.to)
    }
    visiting.delete(node)
    done.add(node)
  }

  for (const start of adjacency.keys()) visit(start)
  return cyclic
}
