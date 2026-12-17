/**
 * Clinical workspace bar: the expand/close control for the Step 5+ pane.
 *
 * The workspace is the SAME React subtree in both modes. This component asks
 * `App` to change where that subtree is laid out; it never renders a second
 * copy of the clinical content, so there is exactly one source of truth and no
 * clinical value can diverge between the normal and expanded views.
 *
 * The control is deliberately a single button element that persists across both
 * modes (only its glyph and accessible name change). Reusing one node means
 * focus is never dropped when the workspace opens or closes: after close the
 * reader is still standing on the control they activated.
 *
 * The two glyphs are drawn inline rather than imported. The project loads no
 * third-party icon set (PRIVACY.md forbids third-party requests, and DESIGN.md
 * keeps the instrument to system type), and both marks are literal rather than
 * decorative: four corner brackets is the conventional "fullscreen" mark for
 * the expand action, an X the conventional close. They inherit `currentColor`
 * so they follow the theme, and their stroke weight matches the hairline rules
 * the rest of the instrument is drawn with.
 */
export interface ClinicalWorkspaceBarProps {
  /** Whether the enclosing workspace currently fills the viewport. */
  readonly isExpanded: boolean
  /** Toggles the workspace between the two-column layout and the expanded view. */
  readonly onToggle: () => void
}

const GLYPH_PROPS = {
  viewBox: '0 0 20 20',
  'aria-hidden': true,
  focusable: 'false',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.75,
  strokeLinecap: 'square',
} as const

/** Four corner brackets: the conventional expand/fullscreen mark. */
function ExpandGlyph() {
  return (
    <svg {...GLYPH_PROPS}>
      <path d="M8 3H3v5" />
      <path d="M12 3h5v5" />
      <path d="M17 12v5h-5" />
      <path d="M3 12v5h5" />
    </svg>
  )
}

/** An X: the conventional close mark. */
function CloseGlyph() {
  return (
    <svg {...GLYPH_PROPS}>
      <path d="M5 5l10 10" />
      <path d="M15 5L5 15" />
    </svg>
  )
}

export function ClinicalWorkspaceBar({ isExpanded, onToggle }: ClinicalWorkspaceBarProps) {
  // The label names the action, not the icon: a reader who cannot see the glyph
  // still knows what the control will do and what state it is in.
  const label = isExpanded ? 'Close expanded clinical workspace' : 'Expand clinical workspace'

  return (
    <div className="workspace-bar">
      {isExpanded ? <p className="workspace-bar__title">Clinical workspace</p> : null}
      <button
        type="button"
        className="workspace-bar__toggle"
        onClick={onToggle}
        aria-label={label}
        aria-expanded={isExpanded}
        title={label}
        data-testid="workspace-toggle"
      >
        {isExpanded ? <CloseGlyph /> : <ExpandGlyph />}
        {/* Visible wording for a reader who does not know the fullscreen glyph.
            Hidden from assistive tech because aria-label already names the action. */}
        <span aria-hidden="true">{isExpanded ? 'Close workspace' : 'Expand workspace'}</span>
      </button>
    </div>
  )
}
