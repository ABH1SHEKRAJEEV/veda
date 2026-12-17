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
  /** Shortened plain-language line drawn inside the node (the full text stays in
   * `sublabel`, the node <title> and the table). */
  readonly displaySublabel: string
  readonly statusLabel: string
  /** The model's provenance sentence — which API field this node came from. */
  readonly detail: string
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
  /** Where the stage label is drawn. A lane that is not a full column (the target-drug lane) anchors its own label. */
  readonly y: number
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
const ROW_H = 64
const NODE_H = 50
const BASELINE_EXTRA = 100

// Three columns, 100px gutters. Total width is 744, which fits the desktop
// result pane at 1:1 with no scaling and no horizontal clipping, so the drawing's
// type stays at its real size. The recommendation consequence sits in the third
// column under the effective phenotype (connected by a vertical edge) rather
// than in a fourth column that used to run off the right edge of the pane.
const COL_MED = { x: PAD, width: 180 }
const COL_ENZYME = { x: 292, width: 150 }
const COL_EFFECTIVE = { x: 542, width: 190 }

const WIDTH = COL_EFFECTIVE.x + COL_EFFECTIVE.width + PAD

const STAGE_LABELS = {
  medication: 'Active medications (perpetrators)',
  target_drug: 'Target drug (evaluated)',
  enzyme: 'Enzyme / gene',
  effective_phenotype: 'Effective phenotype',
  recommendation: 'Recommendation consequence',
} as const

/**
 * Truncation width per node kind.
 *
 * Exhaustive by type: a new `CascadeNodeKind` without an entry here fails the
 * typecheck instead of silently truncating the label to the empty string.
 */
const LABEL_MAX: Record<CascadeNode['kind'], number> = {
  medication: 22,
  enzyme: 18,
  effective_phenotype: 24,
  recommendation: 25,
  genetic_phenotype: 18,
  target_drug: 22,
}

/** Short in-node sublabels that fit the node widths at the drawing's type size. */
const DISPLAY_SUBLABEL: Record<CascadeNode['kind'], string> = {
  medication: 'Active medication (perpetrator)',
  target_drug: 'Evaluated drug',
  enzyme: 'Enzyme / pathway',
  genetic_phenotype: 'Genetic baseline',
  effective_phenotype: 'Medication-adjusted',
  recommendation: 'Recommendation consequence',
}

/**
 * Shorten a machine edge label for the drawing itself.
 *
 * The model keeps the exact API value (the tables and the accessible text quote
 * it verbatim); the picture only needs a short cue that fits the gutter. The
 * mapping is presentation-only and never invents a relationship: every branch
 * restates the label it was given.
 */
function displayEdgeLabel(kind: CascadeEdge['kind'], label: string): string {
  switch (kind) {
    case 'baseline':
      return 'baseline'
    case 'transformation': {
      const match = /^effective_state: (.+)$/.exec(label)
      const value = match ? match[1] : null
      return value ? `state: ${value}` : 'state: none'
    }
    case 'consequence':
      return 'consequence'
    case 'recommendation_basis':
      return 'CPIC guideline'
    case 'interaction':
      if (label === 'no interaction row returned') return 'no row returned'
      if (label === 'not evaluated (no clinical result)') return 'not evaluated'
      return label
  }
}

const STAGE_LABEL_Y = 18

export function layoutCascade(model: CascadeGraphModel, statusLabels: Record<CascadeStatus, string>): GraphLayout {
  const medications = model.nodes.filter((node) => node.kind === 'medication')
  const targetDrugs = model.nodes.filter((node) => node.kind === 'target_drug')
  const enzyme = model.nodes.find((node) => node.kind === 'enzyme')
  const genetic = model.nodes.find((node) => node.kind === 'genetic_phenotype')
  const effective = model.nodes.find((node) => node.kind === 'effective_phenotype')
  const recommendation = model.nodes.find((node) => node.kind === 'recommendation')

  const rows = Math.max(1, medications.length)
  const medicationBandHeight = rows * ROW_H
  // The evaluated (target) drug gets its OWN band below the perpetrator rows,
  // with its own stage label. It is the drug being asked about, not a
  // phenoconverting medication (API_SPEC.md: `target_drug` is not a
  // perpetrator), so drawing it as one more row of the medication list would
  // misstate the relationship it represents (engineering rule 4).
  const targetDrugBandTop = HEADER_H + medicationBandHeight
  const targetDrugBandHeight = targetDrugs.length > 0 ? targetDrugs.length * ROW_H : 0
  const height = HEADER_H + medicationBandHeight + targetDrugBandHeight + BASELINE_EXTRA
  const axisCenterY = HEADER_H + medicationBandHeight / 2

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
      displaySublabel: DISPLAY_SUBLABEL[node.kind],
      statusLabel: statusLabels[node.status],
      detail: node.detail,
      fullText: `${node.label} — ${node.sublabel} — status: ${statusLabels[node.status]}`,
    }
    placed.set(node.id, layoutNode)
    return layoutNode
  }

  medications.forEach((node, index) => {
    const y = HEADER_H + index * ROW_H + (ROW_H - NODE_H) / 2
    place(node, COL_MED.x, y, COL_MED.width)
  })

  targetDrugs.forEach((node, index) => {
    const y = targetDrugBandTop + index * ROW_H + (ROW_H - NODE_H) / 2
    place(node, COL_MED.x, y, COL_MED.width)
  })

  if (enzyme) place(enzyme, COL_ENZYME.x, axisCenterY - NODE_H / 2, COL_ENZYME.width)
  if (effective) {
    place(effective, COL_EFFECTIVE.x, axisCenterY - NODE_H / 2, COL_EFFECTIVE.width)
  }
  // The recommendation consequence is the next step down the same pathway, so
  // it sits directly beneath the effective phenotype in the third column.
  if (recommendation) {
    place(recommendation, COL_EFFECTIVE.x, axisCenterY + ROW_H, COL_EFFECTIVE.width)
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

    // Both drug → gene relationship kinds run from the left column into the
    // enzyme column, so they share geometry: the line ends on the enzyme node's
    // own box (its vertical centre), never in the blank space beside it. The two
    // KINDS stay distinguished by their lane, label and table row.
    if (edge.kind === 'interaction' || edge.kind === 'recommendation_basis') {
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
        labelX: (x1 + x2) / 2,
        labelY: (y1 + y2) / 2 - 4,
        label: displayEdgeLabel(edge.kind, edge.label),
        textAnchor: 'middle',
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
        label: displayEdgeLabel(edge.kind, edge.label),
        textAnchor: 'start',
        interactionId: null,
      })
      continue
    }

    if (edge.kind === 'consequence') {
      // Vertical step from the effective phenotype down to the recommendation
      // consequence in the same column.
      const cx = from.x + from.width / 2
      edges.push({
        id: edge.id,
        kind: edge.kind,
        from: edge.from,
        to: edge.to,
        status: edge.status,
        x1: cx,
        y1: from.y + from.height,
        x2: cx,
        y2: to.y,
        labelX: cx + 10,
        labelY: (from.y + from.height + to.y) / 2 + 4,
        label: displayEdgeLabel(edge.kind, edge.label),
        textAnchor: 'start',
        interactionId: edge.interactionId,
      })
      continue
    }

    // transformation: left-to-right along the axis, both endpoints sitting on
    // the same row.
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
      label: displayEdgeLabel(edge.kind, edge.label),
      textAnchor: 'middle',
      // Passed through rather than dropped: for a recommendation_basis edge this
      // is the guideline evidence row the model cited, and losing it here would
      // silently discard the traceability the model established.
      interactionId: edge.interactionId,
    })
  }

  const columns: LayoutColumn[] = [
    {
      key: 'medication',
      label: STAGE_LABELS.medication,
      x: COL_MED.x,
      y: STAGE_LABEL_Y,
      width: COL_MED.width,
    },
  ]

  if (targetDrugs.length > 0) {
    columns.push({
      key: 'target_drug',
      label: STAGE_LABELS.target_drug,
      // Anchored to the top of its own band, so the lane cannot be read as part
      // of the perpetrator list above it.
      x: COL_MED.x,
      y: targetDrugBandTop - 10,
      width: COL_MED.width,
    })
  }

  columns.push(
    { key: 'enzyme', label: STAGE_LABELS.enzyme, x: COL_ENZYME.x, y: STAGE_LABEL_Y, width: COL_ENZYME.width },
    {
      key: 'effective_phenotype',
      label: STAGE_LABELS.effective_phenotype,
      x: COL_EFFECTIVE.x,
      y: STAGE_LABEL_Y,
      width: COL_EFFECTIVE.width,
    },
  )

  return {
    width: WIDTH,
    height,
    columns,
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
