/**
 * Prototype status notice (Prompt 9 §11: the UI must never call a prototype
 * clinically validated), in the two places it is needed.
 *
 * `PrototypeNoticeDialog` is a gate, not a banner. It opens on load and the
 * workflow behind it is not operable until it is closed: `App` marks the page
 * `aria-hidden`, the scrim takes the pointer, and Tab is kept inside the sheet.
 * Closing it is what lets the page work at all.
 *
 * `PrototypeNoticeMarker` is the one-line caution that stays in the masthead
 * afterwards. It is a button that reopens the dialog rather than static text,
 * because the full wording must not become unreachable once acknowledged: the
 * acknowledgement is a gate, not an erasure of the caution (AGENTS.md Rule #15).
 *
 * The wording of the notice itself is carried over word for word. It is a safety
 * statement, and a layout change must not quietly reword it.
 */
import { useEffect, useRef } from 'react'

/** Everything inside the dialog that can hold focus, for the Tab cycle. */
const FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'

/**
 * An X: the conventional close mark, drawn to the same metrics as the workspace
 * bar's, and `aria-hidden` because the button carries its own accessible name.
 */
function CloseGlyph() {
  return (
    <svg
      viewBox="0 0 20 20"
      aria-hidden
      focusable="false"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="square"
    >
      <path d="M5 5l10 10" />
      <path d="M15 5L5 15" />
    </svg>
  )
}

export interface PrototypeNoticeDialogProps {
  /** Closes the gate. Until it is called the page behind the gate stays inert. */
  readonly onDismiss: () => void
}

export function PrototypeNoticeDialog({ onDismiss }: PrototypeNoticeDialogProps) {
  const sheetRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)

  // The gate is the only thing on screen that can be operated, so focus starts on
  // its control rather than leaving the reader behind it on the gated page.
  useEffect(() => {
    closeRef.current?.focus()
  }, [])

  // Escape closes (R-26, R-32: a dialog must be closable from the keyboard), and
  // Tab cycles within the sheet instead of walking into the page underneath it.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onDismiss()
        return
      }
      if (event.key !== 'Tab') return

      const sheet = sheetRef.current
      if (!sheet) return
      const items = Array.from(sheet.querySelectorAll<HTMLElement>(FOCUSABLE))
      const first = items[0]
      const last = items[items.length - 1]
      if (!first || !last) return

      const active = document.activeElement
      const inside = active !== null && sheet.contains(active)
      const atEdge = event.shiftKey ? active === first : active === last
      if (inside && !atEdge) return

      event.preventDefault()
      ;(event.shiftKey ? last : first).focus()
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onDismiss])

  return (
    <div className="gate" data-testid="prototype-gate">
      <div
        className="gate__sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="prototype-gate-heading"
        ref={sheetRef}
      >
        <button
          type="button"
          className="gate__close"
          onClick={onDismiss}
          aria-label="Close notice"
          title="Close notice"
          ref={closeRef}
          data-testid="prototype-gate-close"
        >
          <CloseGlyph />
        </button>

        <h2 id="prototype-gate-heading">Prototype status</h2>
        <p>
          <strong>Research prototype — not clinically validated.</strong> VEDA demonstrates rule-based
          pharmacogenomic reasoning for a hackathon build. It is not a validated medical device, it is
          not for clinical use, and its output must not be used to make prescribing decisions.
        </p>
        <p className="muted">
          Every genotype and medication shown here is a synthetic test input selected from the reference
          tables. No real patient data is used at any point (PRIVACY.md).
        </p>
        <p className="gate__hint">Close this notice to continue to the workflow.</p>
        <div className="gate__actions">
          <button
            type="button"
            className="gate__continue"
            onClick={onDismiss}
            data-testid="prototype-gate-continue"
          >
            Continue to the workflow
          </button>
        </div>
      </div>
    </div>
  )
}

export interface PrototypeNoticeMarkerProps {
  /** Reopens the gate, so the full caution stays one click away all session. */
  readonly onOpen: () => void
}

/**
 * The standing one-line caution in the masthead.
 *
 * Short enough to cost a single line, and still specific: it names the status and
 * says what it forbids. No em dash, no decoration, and no claim beyond what the
 * build actually is.
 */
export function PrototypeNoticeMarker({ onOpen }: PrototypeNoticeMarkerProps) {
  return (
    <button
      type="button"
      className="masthead__caution"
      onClick={onOpen}
      aria-haspopup="dialog"
      data-testid="prototype-notice-marker"
    >
      Research prototype. Not clinically validated. Not for clinical use.
    </button>
  )
}
