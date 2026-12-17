/**
 * Loading skeleton — presentation only.
 *
 * During a recompute, every clinical value is withdrawn (App.tsx keeps no
 * stale result on screen), which previously left the step-6 slot as a text
 * notice over an empty region and the cascade slot empty until the response
 * arrived. The skeleton is the shape of what is arriving, so the recomputing
 * screen keeps its structure instead of flashing blank.
 *
 * It renders NO clinical content: no value, term, badge or dose text that
 * could be misread as data. Blocks are empty and labelled for assistive tech
 * by the panel that hosts them (aria-busy + the existing status regions).
 *
 * Motion: the shimmer is the interface's only keyframe animation. It exists
 * to distinguish "recomputing" from "empty", and it stops under
 * `prefers-reduced-motion`, which DESIGN.md's MOTION 1 dial already requires.
 */
import type { CSSProperties } from 'react'

export interface SkeletonPanelProps {
  /** Accessible name for the placeholder region. */
  readonly label: string
  /** Ordered block heights, in rem. Each maps to one expected content row. */
  readonly rows?: readonly number[]
  /** Rendering surface. Matches the panel classes so the skeleton fills the slot. */
  readonly variant?: 'panel' | 'subpanel'
}

export function SkeletonPanel({ label, rows, variant = 'panel' }: SkeletonPanelProps) {
  const blocks = rows ?? [1, 0.85, 0.85, 1]
  return (
    <div
      className={`skeleton ${variant}`}
      role="img"
      aria-label={label}
      data-testid="loading-skeleton"
    >
      {blocks.map((height, index) => (
        <span
          key={index}
          className="skeleton__block"
          style={{ '--skeleton-h': `${height}rem` } as CSSProperties}
        />
      ))}
    </div>
  )
}

/**
 * The cascade skeleton: the plate rectangle the figure will occupy, with a
 * greyed node grid in the places the drawn nodes land (three columns,
 * left-to-right: medications, enzyme, phenotypes/recommendation). Geometry
 * only — it asserts nothing about the coming result.
 */
export function CascadeSkeleton({ label }: { readonly label: string }) {
  return (
    <div
      className="skeleton skeleton--cascade"
      role="img"
      aria-label={label}
      data-testid="cascade-skeleton"
    >
      <div className="skeleton__plate" aria-hidden="true">
        <span className="skeleton__node" style={{ left: '6%', top: '18%' }} />
        <span className="skeleton__node" style={{ left: '6%', top: '46%' }} />
        <span className="skeleton__node" style={{ left: '6%', top: '74%' }} />
        <span
          className="skeleton__node skeleton__node--enzyme"
          style={{ left: '40%', top: '42%' }}
        />
        <span className="skeleton__node" style={{ left: '74%', top: '18%' }} />
        <span className="skeleton__node" style={{ left: '74%', top: '56%' }} />
      </div>
      <span
        className="skeleton__block"
        style={{ '--skeleton-h': '0.85rem' } as CSSProperties}
      />
      <span
        className="skeleton__block"
        style={{ '--skeleton-h': '0.85rem' } as CSSProperties}
      />
    </div>
  )
}
