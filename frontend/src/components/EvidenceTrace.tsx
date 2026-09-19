/**
 * Evidence trace (Prompt 11 §1/§5/§6).
 *
 * Two halves of the same question — "Why did VEDA produce this, and which
 * sourced rows support it?":
 *
 *   - the structured evidence table, built from the response's own
 *     `evidence_sources` (row id, source class with its epistemic weight, the
 *     citation, and the row's structured fields);
 *   - the reasoning trace, partitioned into the pipeline stage that produced
 *     each entry and quoted VERBATIM.
 *
 * Nothing is paraphrased, no citation is composed, and an entry that matches no
 * documented stage token is still displayed (under "Further trace entries")
 * rather than dropped. Gaps are disclosed explicitly: a row returned without a
 * citation says so, a `contributing_edges` entry with no matching evidence row
 * says so, and an empty trace says so.
 */
import { Fragment } from 'react'

import type { EvidenceRow, EvidenceSummary, PartitionedTrace } from '../state/evidenceTrace'

export interface EvidenceTraceProps {
  readonly trace: PartitionedTrace
  readonly rows: readonly EvidenceRow[]
  readonly summary: EvidenceSummary
}

function EvidenceTable({
  rows,
  summary,
}: {
  readonly rows: readonly EvidenceRow[]
  readonly summary: EvidenceSummary
}) {
  if (rows.length === 0) {
    return (
      <p role="alert" data-testid="evidence-missing">
        The API returned no structured evidence rows for this result, so there is nothing to cite
        here. This is reported rather than filled in: no evidence row is composed by the interface.
      </p>
    )
  }

  return (
    <div className="table-scroll">
      <table data-testid="evidence-sources">
        <caption>
          Structured provenance for the evidence actually used. <code>source_class</code> records
          the epistemic weight of each row: a CPIC guideline row is not the same kind of claim as
          VEDA&rsquo;s own arithmetic over an interaction row. The &ldquo;role&rdquo; column states
          whether an interaction row is also listed in <code>contributing_edges</code> (so it moved
          the activity score) or was returned and disclosed without changing it.
        </caption>
        <thead>
          <tr>
            <th scope="col">Kind</th>
            <th scope="col">Row</th>
            <th scope="col">Source class</th>
            <th scope="col">Citation</th>
            <th scope="col">Role</th>
            <th scope="col">Structured row content</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${row.kind}-${row.rowId ?? 'no-row-id'}-${index}`}>
              <td>{row.kind}</td>
              <td data-testid={`evidence-row-id-${index}`}>
                {row.rowId ?? 'no row id returned'}
              </td>
              <td title={row.sourceClassTerm.description}>
                {row.sourceClassTerm.label}
              </td>
              <td data-testid={`evidence-citation-${index}`}>
                {row.citationMissing ? (
                  <span className="muted">no citation was returned for this row</span>
                ) : (
                  row.citation
                )}
              </td>
              <td data-testid={`evidence-role-${index}`}>{row.roleTerm.label}</td>
              <td>
                {/* Fragment (not a wrapper element): `.kv` lays out its own
                    direct dt/dd children as a grid. */}
                <dl className="kv" data-testid={`evidence-fields-${index}`}>
                  {row.fields.map((field) => (
                    <Fragment key={`${field.name}=${field.value}`}>
                      <dt>{field.name}</dt>
                      <dd>{field.value}</dd>
                    </Fragment>
                  ))}
                </dl>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {summary.rowsMissingCitation.length > 0 ? (
        <p className="muted" data-testid="evidence-citation-gap">
          {summary.rowsMissingCitation.length} evidence row(s) came back without a citation. The gap
          is reported, not filled in.
        </p>
      ) : null}

      {summary.unmatchedContributedEdges.length > 0 ? (
        <p role="alert" data-testid="evidence-unmatched-edges">
          The API listed the following interaction(s) as contributing to the activity score but
          returned no matching evidence row for them:{' '}
          {summary.unmatchedContributedEdges.join(', ')}. The effect cannot be traced to a sourced
          row from this response.
        </p>
      ) : null}
    </div>
  )
}

export function EvidenceTrace({ trace, rows, summary }: EvidenceTraceProps) {
  return (
    <div data-testid="evidence-trace">
      <h4>Which evidence supports this?</h4>
      <p className="muted">
        {summary.isEmpty
          ? 'No structured evidence rows were returned.'
          : `${summary.total} structured evidence row(s): ${summary.byKind
              .map((entry) => `${entry.count} × ${entry.label}`)
              .join(', ')}.`}
      </p>
      <EvidenceTable rows={rows} summary={summary} />

      <h4>Reasoning trace (quoted verbatim)</h4>
      <p className="muted">
        Each group below is the part of the trace written by that stage of the pipeline. The entries
        are quoted exactly as the API returned them; tokens such as{' '}
        <code>source_class=…</code>, references to the project&rsquo;s own audit and design
        documents, and the row identifiers are the engine&rsquo;s provenance markers. Nothing has
        been reworded, reordered within a stage, or removed.
      </p>

      <div data-testid="reasoning-path">
        {trace.totalEntries === 0 ? (
          <p role="alert" data-testid="reasoning-path-missing">
            No reasoning path was returned. A clinical result without a traceable reasoning path
            must not be relied upon.
          </p>
        ) : (
          trace.stages
            .filter((stage) => stage.entries.length > 0)
            .map((stage) => (
              <section key={stage.key} data-testid={`trace-stage-${stage.key}`}>
                <h5>{stage.label}</h5>
                <p className="muted">{stage.description}</p>
                <ol className="trace">
                  {stage.entries.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ol>
              </section>
            ))
        )}

        {trace.unclassified.length > 0 ? (
          <section data-testid="trace-stage-unclassified">
            <h5>Further trace entries (stage not recognised by this build)</h5>
            <p className="muted">
              These entries did not match any pipeline stage this build knows. They are shown
              unmodified rather than hidden, and no stage is attributed to them.
            </p>
            <ol className="trace">
              {trace.unclassified.map((entry) => (
                <li key={entry}>{entry}</li>
              ))}
            </ol>
          </section>
        ) : null}
      </div>

      {!trace.stages.every((stage) => stage.entries.length > 0) ? (
        <p className="muted" data-testid="trace-absent-stages">
          No trace entry was returned for:{' '}
          {trace.stages
            .filter((stage) => stage.entries.length === 0)
            .map((stage) => stage.label)
            .join('; ')}
          . An absent stage is reported as absent — it is not evidence that the stage was skipped.
        </p>
      ) : null}
    </div>
  )
}
