/**
 * Prototype status banner (Prompt 9 §11: the UI must never call a prototype
 * clinically validated).
 *
 * This is deliberately the first thing on the page and is never dismissible —
 * a result must not be readable without this context next to it.
 */
export function PrototypeBanner() {
  return (
    <aside className="banner banner--prototype" role="note" aria-label="Prototype status">
      <p>
        <strong>Research prototype — not clinically validated.</strong> VEDA demonstrates rule-based
        pharmacogenomic reasoning for a hackathon build. It is not a validated medical device, it is
        not for clinical use, and its output must not be used to make prescribing decisions.
      </p>
      <p className="muted">
        Every genotype and medication shown here is a synthetic test input selected from the
        reference tables. No real patient data is used at any point (PRIVACY.md).
      </p>
    </aside>
  )
}
