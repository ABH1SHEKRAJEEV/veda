/**
 * Cascade Visualization Panel (UI_SPEC.md §3, Prompt 10).
 *
 * A node-link view of the SAME computation the recommendation used:
 *
 *   [active medications] --interaction--> [enzyme] --transformation--> [effective phenotype]
 *                                          ^                                       |
 *                                          |                               consequence
 *                              [genetic phenotype]                               v
 *                                (baseline, no medications)            [recommendation]
 *
 * Every node and edge is derived from a structured API field by
 * `buildCascadeGraph` — this component only draws and makes them selectable. It
 * computes no clinical value, and it invents no relationship (Prompt 10 §2).
 *
 * Accessibility and resilience notes:
 *  - The `<svg>` is a labelled `role="group"`, NOT `role="img"`: its medication
 *    nodes are real focusable buttons, and an `img` role would hide them from
 *    assistive technology while leaving them keyboard-focusable.
 *  - A complete semantic table + interaction list is always rendered beside the
 *    drawing, so nothing depends on seeing the picture (Prompt 10 §10).
 *  - Status is carried as text on every node, edge label and table row; colour
 *    and stroke pattern are redundant channels only (Prompt 10 §8).
 *  - The drawing scrolls rather than clipping, and a degenerate payload (no
 *    nodes, cycles, unknown statuses, duplicate rows) degrades to a disclosure
 *    instead of a crash (Prompt 10 §7).
 */
import { useMemo, useState } from 'react'

import type {
  ContributingEdge,
  EffectiveState,
  EvidenceSource,
  RecommendationAction,
} from '../types/api'
import {
  CASCADE_LEGEND,
  CASCADE_STATUS_LABELS,
  NODE_ID,
  buildCascadeGraph,
  type CascadeGraphInput,
  type CascadeQueryState,
  type InteractionRecord,
} from '../state/cascadeGraph'
import { detectCycles, layoutCascade } from '../state/cascadeLayout'
import { SHIFT_LABELS, shiftDirection } from './cascadeShift'
import { InteractionDetails } from './InteractionDetails'

export interface CascadeGraphProps {
  readonly gene: string
  readonly geneticPhenotype: string | null
  readonly effectivePhenotype: string | null
  readonly effectiveState: EffectiveState | null
  readonly geneticActivityScore: number | null
  readonly effectiveActivityScore: number | null
  readonly edges: readonly ContributingEdge[]
  readonly evidenceSources: readonly EvidenceSource[]
  readonly activeMedications: readonly string[]
  readonly recommendationAction: RecommendationAction | null
  readonly queryState: CascadeQueryState
  /** Engine disclosure prose — rendered verbatim, never parsed (see cascadeGraph.ts). */
  readonly warnings: readonly string[]
}

export function CascadeGraph({
  gene,
  geneticPhenotype,
  effectivePhenotype,
  effectiveState,
  geneticActivityScore,
  effectiveActivityScore,
  edges,
  evidenceSources,
  activeMedications,
  recommendationAction,
  queryState,
  warnings,
}: CascadeGraphProps) {
  // Memoized on the inputs that actually change the graph. The parsed API
  // payload is a stable reference between renders, so a re-render caused by an
  // unrelated parent update rebuilds nothing (Prompt 10 §9: no optimization
  // without a reason — this is the reason).
  const model = useMemo(
    () =>
      buildCascadeGraph({
        gene,
        geneticPhenotype,
        effectivePhenotype,
        effectiveState,
        geneticActivityScore,
        effectiveActivityScore,
        edges,
        evidenceSources,
        activeMedications,
        recommendationAction,
        queryState,
      } satisfies CascadeGraphInput),
    [
      gene,
      geneticPhenotype,
      effectivePhenotype,
      effectiveState,
      geneticActivityScore,
      effectiveActivityScore,
      edges,
      evidenceSources,
      activeMedications,
      recommendationAction,
      queryState,
    ],
  )

  const layout = useMemo(() => layoutCascade(model, CASCADE_STATUS_LABELS), [model])
  const cyclicEdges = useMemo(() => detectCycles(model.edges), [model])
  const [selectedInteractionId, setSelectedInteractionId] = useState<string | null>(null)

  const recordsByNodeId = useMemo(() => {
    const map = new Map<string, InteractionRecord[]>()
    for (const record of model.interactions) {
      const key = NODE_ID.medication(record.drug)
      const list = map.get(key)
      if (list) list.push(record)
      else map.set(key, [record])
    }
    return map
  }, [model])

  const selected = model.interactions.find((record) => record.id === selectedInteractionId) ?? null
  const direction = shiftDirection(geneticPhenotype, effectivePhenotype, effectiveState)

  if (!gene) {
    return (
      <div className="subpanel" aria-labelledby="cascade-heading">
        <h3 id="cascade-heading">Enzyme–drug cascade</h3>
        <p className="muted">Select a gene to visualize the cascade.</p>
      </div>
    )
  }

  const svgLabel = `Cascade for ${gene}: ${model.interactions.length} interaction relationship(s), effective phenotype ${
    effectivePhenotype ?? 'not resolved'
  }. Medications: ${activeMedications.join(', ') || 'none'}.`

  return (
    <div className="subpanel" aria-labelledby="cascade-heading">
      <h3 id="cascade-heading">Enzyme–drug cascade</h3>
      <p className="muted">
        Each relationship below corresponds to a structured field in the API response — the
        interaction rows it cited, the edges it listed as contributing, and the phenotype fields it
        computed. No relationship is inferred.
      </p>

      <ul className="legend" data-testid="cascade-legend">
        {CASCADE_LEGEND.map((entry) => (
          <li key={entry.status}>
            <span className={`legend__swatch legend__swatch--${entry.status}`} aria-hidden="true" />
            <span className="legend__label">{entry.label}</span>
            <span className="muted"> — {entry.meaning}</span>
          </li>
        ))}
      </ul>

      {cyclicEdges.length > 0 ? (
        <p role="alert" data-testid="cascade-cycle-warning">
          The API returned a relationship set containing a cycle ({cyclicEdges.join(', ')}). The
          drawn direction cannot be trusted for those relationships; treat them as unordered.
        </p>
      ) : null}

      {model.issues.length > 0 ? (
        <ul className="muted" data-testid="cascade-issues">
          {model.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      ) : null}

      {layout.nodes.length === 0 ? (
        <p className="muted" data-testid="cascade-empty">
          No cascade data is available for this query.
        </p>
      ) : (
        <figure className="cascade__figure">
          <div className="cascade__scroll" data-testid="cascade-scroll">
            <svg
              className="cascade"
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              width={layout.width}
              height={layout.height}
              role="group"
              aria-label={svgLabel}
              data-testid="cascade-svg"
            >
              {layout.columns.map((column) => (
                <text key={column.key} x={column.x} y={18} className="cascade__col">
                  {column.label}
                </text>
              ))}

              {layout.edges.map((edge) => (
                <g key={edge.id} data-testid={`cascade-edge-${edge.id}`}>
                  <line
                    x1={edge.x1}
                    y1={edge.y1}
                    x2={edge.x2}
                    y2={edge.y2}
                    className={`cascade__edge cascade__edge--${edge.status}`}
                  >
                    <title>{`${edge.label} — status: ${CASCADE_STATUS_LABELS[edge.status]}`}</title>
                  </line>
                  <text
                    x={edge.labelX}
                    y={edge.labelY}
                    className="cascade__edgelabel"
                    textAnchor={edge.textAnchor}
                  >
                    {edge.label}
                  </text>
                </g>
              ))}

              {layout.nodes.map((node) => {
                const nodeRecords = recordsByNodeId.get(node.id)
                const interactive = node.kind === 'medication' && (nodeRecords?.length ?? 0) > 0
                const isSelected =
                  interactive && nodeRecords!.some((record) => record.id === selectedInteractionId)
                const className = `cascade__node cascade__node--${node.status}${
                  isSelected ? ' cascade__node--selected' : ''
                }`

                const shape = (
                  <>
                    <rect
                      x={node.x}
                      y={node.y}
                      width={node.width}
                      height={node.height}
                      rx={6}
                      className={className}
                    />
                    <text x={node.x + node.width - 6} y={node.y + 13} className="cascade__status" textAnchor="end">
                      {node.statusLabel}
                    </text>
                    <text x={node.x + 8} y={node.y + 28} className="cascade__label">
                      {node.displayLabel}
                    </text>
                    <text x={node.x + 8} y={node.y + 41} className="cascade__sublabel">
                      {node.sublabel}
                    </text>
                  </>
                )

                const accessibleLabel = `${node.fullText}${
                  interactive ? '. Activate to show this interaction’s details.' : ''
                }`

                return interactive ? (
                  <g
                    key={node.id}
                    role="button"
                    tabIndex={0}
                    aria-pressed={isSelected}
                    aria-label={accessibleLabel}
                    data-testid={`cascade-node-${node.id}`}
                    onClick={() => setSelectedInteractionId(nodeRecords![0]!.id)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault()
                        setSelectedInteractionId(nodeRecords![0]!.id)
                      }
                    }}
                  >
                    <title>{accessibleLabel}</title>
                    {shape}
                  </g>
                ) : (
                  <g key={node.id} data-testid={`cascade-node-${node.id}`} aria-label={accessibleLabel}>
                    <title>{accessibleLabel}</title>
                    {shape}
                  </g>
                )
              })}
            </svg>
          </div>
          <figcaption className="muted">
            {SHIFT_LABELS[direction]}. Genetic phenotype:{' '}
            {geneticPhenotype ?? 'not resolved'} → effective phenotype:{' '}
            {effectivePhenotype ?? 'not resolved'}.
          </figcaption>
        </figure>
      )}

      {selected ? (
        <InteractionDetails record={selected} onClear={() => setSelectedInteractionId(null)} />
      ) : model.interactions.length > 0 ? (
        <p className="muted" data-testid="cascade-selection-hint">
          Select a medication node or an interaction below to see its perpetrator, pathway,
          direction, strength, evidence row and clinical effect.
        </p>
      ) : null}

      {/* ---------------------------------------------------------------- */}
      {/* Accessible equivalent — always rendered, for every viewport width */}
      {/* ---------------------------------------------------------------- */}
      <div className="cascade__text" data-testid="cascade-text">
        <p>
          <strong>{SHIFT_LABELS[direction]}.</strong>{' '}
          {geneticPhenotype ? `Genetic phenotype: ${geneticPhenotype}. ` : ''}
          {effectivePhenotype
            ? `Effective phenotype: ${effectivePhenotype}.`
            : 'Effective phenotype: not resolved.'}
        </p>

        <h4>Relationships</h4>
        <div className="table-scroll">
          <table data-testid="cascade-relationships">
            <caption>
              Every relationship drawn above, with the API field it came from and its status.
            </caption>
            <thead>
              <tr>
                <th scope="col">Relationship</th>
                <th scope="col">From → To</th>
                <th scope="col">Status</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {layout.edges.map((edge) => (
                <tr key={edge.id}>
                  <td>{edge.kind}</td>
                  <td>
                    {labelForNodeId(layout.nodes, edge.from)} → {labelForNodeId(layout.nodes, edge.to)}
                  </td>
                  <td>{CASCADE_STATUS_LABELS[edge.status]}</td>
                  <td>{edge.label}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <h4>Interaction rows returned for this query</h4>
        {model.interactions.length === 0 ? (
          <p className="muted">
            No active medication was supplied, so no interaction row exists for this cascade.
          </p>
        ) : (
          <ul data-testid="cascade-interactions">
            {model.interactions.map((record) => (
              <li key={record.id}>
                <button
                  type="button"
                  onClick={() => setSelectedInteractionId(record.id)}
                  aria-pressed={record.id === selectedInteractionId}
                  data-testid={`select-interaction-${record.id}`}
                >
                  {record.drug} — {record.strength} {record.interactionType} of {record.enzyme}
                </button>{' '}
                <span className="muted">
                  [{CASCADE_STATUS_LABELS[record.visualStatus]}] {record.clinicalEffect}
                </span>
              </li>
            ))}
          </ul>
        )}

        {warnings.length > 0 ? (
          <>
            <h4>Engine disclosures (verbatim)</h4>
            <ul data-testid="cascade-warnings">
              {warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          </>
        ) : null}
      </div>
    </div>
  )
}

function labelForNodeId(
  nodes: readonly { id: string; fullLabel: string }[],
  id: string,
): string {
  return nodes.find((node) => node.id === id)?.fullLabel ?? id
}
