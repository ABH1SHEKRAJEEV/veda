/**
 * Evidence & confidence summary (Prompt 11 §2/§7).
 *
 * A structured read-out of the states the API actually returned, organised by
 * the question each one answers. It exists so a reader never has to decide for
 * themselves whether "High confidence" and "Strong evidence" are the same kind
 * of claim, or whether silence about a question means the question was checked.
 *
 * HARD RULE: no numeric confidence score is produced here. There is no such
 * field in the contract, and inventing a 0–100 figure from structured states
 * would be exactly the manufactured confidence Prompt 11 §2 prohibits.
 *
 * Severity is carried by the WORD ("Review" / "Reported"), never by colour
 * alone (Prompt 11 §7, Prompt 9 §9).
 */
import type { EvidenceSignal } from '../state/evidenceTrace'

export interface ConfidencePanelProps {
  readonly signals: readonly EvidenceSignal[]
}

export function ConfidencePanel({ signals }: ConfidencePanelProps) {
  const cautions = signals.filter((signal) => signal.severity === 'caution').length

  return (
    <section
      className="subpanel"
      aria-labelledby="confidence-heading"
      data-testid="confidence-summary"
    >
      <h3 id="confidence-heading">Evidence &amp; confidence</h3>

      <p className="muted" data-testid="confidence-no-score">
        These are the structured states the API returned, not a confidence score. The confidence
        badge above reports the diplotype call&rsquo;s own value; this panel reports every evidence
        field separately. VEDA composes no probability, no percentage and no 0–100 rating, and the
        API defines none. Each statement below is true only of the field it names.
      </p>

      <details className="confidence__details">
        <summary>
          {signals.length} structured signal{signals.length === 1 ? '' : 's'}
          {cautions > 0 ? `, ${cautions} marked Review` : ', none marked Review'} (open to inspect
          each field)
        </summary>

        <ul className="signals" data-testid="confidence-signals">
          {signals.map((signal) => (
            <li
              key={signal.key}
              data-testid={`confidence-signal-${signal.key}`}
              data-severity={signal.severity}
            >
              <p className="signal__head">
                <span className="badge">
                  {signal.severity === 'caution' ? 'Review' : 'Reported'}
                </span>{' '}
                <strong>{signal.label}</strong>{' '}
                <span className="muted signal__question">— asked: {signal.question}</span>
              </p>
              <p className="signal__value" data-testid={`confidence-value-${signal.key}`}>
                <strong>{signal.value}</strong>
              </p>
              <p className="muted signal__detail">{signal.detail}</p>
            </li>
          ))}
        </ul>
      </details>

      {cautions > 0 ? (
        <p role="status" data-testid="confidence-caution-count">
          {cautions} of these {signals.length} signals {cautions === 1 ? 'is' : 'are'} marked
          &ldquo;Review&rdquo;: they describe a limitation the API disclosed. None of them is a
          scored judgement by the interface.
        </p>
      ) : (
        <p className="muted" data-testid="confidence-no-cautions">
          None of these {signals.length} signals carries a limitation flag from the API. That is a
          statement about the fields, not a claim that the result is clinically certain.
        </p>
      )}
    </section>
  )
}
