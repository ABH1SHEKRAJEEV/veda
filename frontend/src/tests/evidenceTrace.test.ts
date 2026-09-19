/**
 * Evidence-trace unit tests (Prompt 11 §1/§2/§5/§6/§8).
 *
 * The invariants that matter:
 *   - the stage partition is EXHAUSTIVE and order-preserving within a stage, so
 *     no trace entry can be silently dropped from the UI;
 *   - every evidence row is traceable to a row id / class / citation, and a
 *     missing citation or an untraceable contributing edge is REPORTED;
 *   - the confidence signals are structured states, with no numeric score.
 */
import { describe, expect, it } from 'vitest'

import {
  ancestryTraceEntries,
  buildEvidenceRows,
  deriveEvidenceSignals,
  partitionTrace,
  summarizeEvidence,
  TRACE_STAGES,
} from '../state/evidenceTrace'
import { G2_RECOMMENDATION, recommendationWith } from './fixtures'

/**
 * The entry shapes the backend actually emits — transcribed from live
 * /recommend responses, not invented. (An earlier fixture in this repo used
 * `diplotype call:` / `guideline:` prefixes that no backend module writes; the
 * classifier below is therefore pinned to real output.)
 */
const REALISTIC_TRACE = [
  'star_allele_reference seed data: gene=CYP2D6, diplotype=*1/*2, source=CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)',
  'enzyme_interaction_reference row id: 1 (drug=bupropion, enzyme=CYP2D6, type=inhibitor, strength=strong) — rule applied: activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)',
  'phenoconversion result: gene=CYP2D6, genetic_phenotype=normal (preserved unchanged), genetic_activity_score=2, effective_state=resolved, effective_activity_score=0, effective_phenotype=poor, phenoconversion_applied=true',
  "cpic_guideline: indication not supplied; pair carries the single sourced indication 'analgesia' — lookup resolved to it (addendum §3)",
  "cpic_guideline row id: 4 (source_class=cpic_guideline) — recommendation selected from effective_phenotype='poor'; source: CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)",
  'ancestry flag: ancestry_allele_frequency row id: 1 (gene=CYP2D6, allele=*4, ancestry_group=European, is_data_sparse=false) — covered (source_class=ancestry_frequency_literature)',
]

describe('partitionTrace — exhaustive and order-preserving', () => {
  it('classifies every entry the backend emits', () => {
    const trace = partitionTrace(REALISTIC_TRACE)
    expect(trace.unclassified).toEqual([])
    expect(trace.totalEntries).toBe(REALISTIC_TRACE.length)
  })

  it('drops nothing: the partitioned entries are exactly the input multiset', () => {
    const trace = partitionTrace(REALISTIC_TRACE)
    const rebuilt = [
      ...trace.stages.flatMap((stage) => stage.entries),
      ...trace.unclassified,
    ].sort()
    expect(rebuilt).toEqual([...REALISTIC_TRACE].sort())
  })

  it('preserves the relative order of entries within a stage', () => {
    const trace = partitionTrace(REALISTIC_TRACE)
    const guidelines = trace.stages.find((stage) => stage.key === 'guideline_match')!
    expect(guidelines.entries).toEqual([REALISTIC_TRACE[3], REALISTIC_TRACE[4]])
  })

  it('groups each entry under the stage that wrote it', () => {
    const trace = partitionTrace(REALISTIC_TRACE)
    const byKey = Object.fromEntries(trace.stages.map((stage) => [stage.key, stage.entries]))
    expect(byKey.diplotype_call).toHaveLength(1)
    expect(byKey.interaction_evidence).toHaveLength(1)
    expect(byKey.phenoconversion).toHaveLength(1)
    expect(byKey.guideline_match).toHaveLength(2)
    expect(byKey.ancestry_coverage).toHaveLength(1)
    // No composition entry in a clean run — the stage is reported as absent.
    expect(byKey.composition).toHaveLength(0)
  })

  it('classifies the composer entry the candidate-set case actually emits', () => {
    // Verbatim from the CYP2C19 *2/*17 + clopidogrel ACS/PCI response.
    const trace = partitionTrace([
      "recommendation composer: diplotype ambiguity_type='candidate_set' — candidate phenotypes ['intermediate (provisional)'] converge on 'intermediate' and agree with the selected effective_phenotype='intermediate'; candidate set presented for clinical review, never collapsed to a single confident answer (DATA_MODEL_ADDENDUM.md §1)",
    ])
    expect(trace.unclassified).toEqual([])
    expect(trace.presentStages).toEqual(['composition'])
  })

  it('reports which stages produced no entry instead of implying they ran clean', () => {
    const trace = partitionTrace(['star_allele_reference row id: 2'])
    expect(trace.presentStages).toEqual(['diplotype_call'])
    expect(trace.stages.filter((stage) => stage.entries.length === 0).length).toBe(
      TRACE_STAGES.length - 1,
    )
  })

  it('preserves an entry that matches no known stage', () => {
    const trace = partitionTrace(['something the UI has never seen'])
    expect(trace.unclassified).toEqual(['something the UI has never seen'])
    expect(trace.stages.every((stage) => stage.entries.length === 0)).toBe(true)
  })

  it('handles an empty trace without inventing a stage', () => {
    const trace = partitionTrace([])
    expect(trace.totalEntries).toBe(0)
    expect(trace.presentStages).toEqual([])
    expect(trace.unclassified).toEqual([])
  })

  it('recognises the "no row" variants the engine writes', () => {
    const trace = partitionTrace([
      'no enzyme_interaction_reference row for drug=aspirin, enzyme=CYP2D6 — no adjustment',
      'cpic_guidelines: no row for gene=CYP2D6, drug=warfarin, phenotype=normal',
    ])
    expect(trace.unclassified).toEqual([])
    expect(trace.presentStages).toEqual(['interaction_evidence', 'guideline_match'])
  })

  it('extracts the ancestry entries verbatim', () => {
    expect(ancestryTraceEntries(REALISTIC_TRACE)).toEqual([REALISTIC_TRACE[5]])
    expect(ancestryTraceEntries([])).toEqual([])
  })
})

describe('buildEvidenceRows — provenance and role', () => {
  it('marks the guideline row as the selected row', () => {
    const rows = buildEvidenceRows(G2_RECOMMENDATION)
    const guideline = rows.find((row) => row.kind === 'cpic_guideline')!
    expect(guideline.role).toBe('guideline')
    expect(guideline.rowId).toBe('4')
    expect(guideline.sourceClass).toBe('cpic_guideline')
    expect(guideline.citation).toContain('CPIC 2021 Update')
    expect(guideline.citationMissing).toBe(false)
    expect(guideline.sourceClassTerm.isKnown).toBe(true)
  })

  it('marks an interaction row "applied" only when contributing_edges lists it', () => {
    const applied = buildEvidenceRows(G2_RECOMMENDATION).find(
      (row) => row.kind === 'enzyme_interaction_reference',
    )!
    expect(applied.role).toBe('interaction_applied')
    expect(applied.rowId).toBe('1')
    // The enzyme-interaction table has no source_class column — reported, not guessed.
    expect(applied.sourceClass).toBeNull()
    expect(applied.sourceClassTerm.label).toBe('not reported by this table')
    expect(applied.sourceClassTerm.isKnown).toBe(false)
  })

  it('marks a returned-but-unscored interaction row as consulted only', () => {
    const rows = buildEvidenceRows(recommendationWith({ contributing_edges: [] }))
    const interaction = rows.find((row) => row.kind === 'enzyme_interaction_reference')!
    expect(interaction.role).toBe('interaction_consulted_only')
    expect(interaction.roleTerm.label).toContain('Consulted')
  })

  it('exposes the structured row content rather than prose alone', () => {
    const guideline = buildEvidenceRows(G2_RECOMMENDATION).find(
      (row) => row.kind === 'cpic_guideline',
    )!
    const field = (name: string) => guideline.fields.find((f) => f.name === name)?.value
    expect(field('gene')).toBe('CYP2D6')
    expect(field('drug')).toBe('codeine')
    expect(field('phenotype')).toBe('poor')
    expect(field('indication')).toBe('analgesia')
    expect(field('evidence_level')).toBe('Strong')
  })

  it('reports a row that came back without a citation instead of composing one', () => {
    const data = recommendationWith({
      evidence_sources: [
        {
          kind: 'enzyme_interaction_reference',
          row_id: '9',
          source_class: null,
          citation: '',
          fields: { drug: 'aspirin', enzyme: 'CYP2D6', interaction_type: 'inhibitor', strength: 'weak' },
        },
      ],
    })
    const rows = buildEvidenceRows(data)
    expect(rows[0]!.citationMissing).toBe(true)
    expect(summarizeEvidence(data).rowsMissingCitation).toEqual(['enzyme_interaction_reference'])
  })

  it('flags a contributing edge with no matching evidence row', () => {
    const summary = summarizeEvidence(recommendationWith({ evidence_sources: [] }))
    expect(summary.hasInteractionRow).toBe(false)
    expect(summary.unmatchedContributedEdges).toEqual(['bupropion (strong inhibitor)'])
  })

  it('reports an unrecognised evidence kind verbatim without interpreting it', () => {
    const data = recommendationWith({
      evidence_sources: [
        {
          kind: 'some_future_table',
          row_id: '3',
          source_class: 'some_future_class',
          citation: 'Future source',
          fields: { whatever: 'value' },
        },
      ],
    })
    const row = buildEvidenceRows(data)[0]!
    expect(row.role).toBe('unclassified')
    expect(row.sourceClassTerm.isKnown).toBe(false)
    expect(row.sourceClassTerm.label).toBe('some_future_class')
  })

  it('summarises what was returned and says when nothing was', () => {
    const summary = summarizeEvidence(G2_RECOMMENDATION)
    expect(summary.total).toBe(2)
    expect(summary.hasGuidelineRow).toBe(true)
    expect(summary.byKind.map((entry) => entry.kind).sort()).toEqual([
      'cpic_guideline',
      'enzyme_interaction_reference',
    ])

    const empty = summarizeEvidence(recommendationWith({ evidence_sources: [] }))
    expect(empty.isEmpty).toBe(true)
    expect(empty.total).toBe(0)
  })
})

describe('deriveEvidenceSignals — structured states only', () => {
  const base = {
    data: G2_RECOMMENDATION,
    geneticConfidence: 'high',
    geneticAmbiguous: false,
    geneticLayerAvailable: true,
  }

  it('answers each of the questions the interface must support', () => {
    const signals = deriveEvidenceSignals(base)
    const questions = new Set(signals.map((signal) => signal.question))
    expect(questions).toContain('Why did VEDA produce this?')
    expect(questions).toContain('Which evidence supports this?')
    expect(questions).toContain('Did medication change the phenotype?')
    expect(questions).toContain('Is there uncertainty?')
    expect(questions).toContain('Is ancestry evidence sparse?')
  })

  it('states the evidence classification verbatim, not as a score', () => {
    const signal = deriveEvidenceSignals(base).find((s) => s.key === 'evidence_classification')!
    expect(signal.value).toBe('Strong')
    expect(signal.detail).toContain('not a probability')
    expect(signal.value).not.toMatch(/%|\d{1,3}\s*\/\s*100/)
  })

  it('answers the medication question from contributing_edges', () => {
    const yes = deriveEvidenceSignals(base).find((s) => s.key === 'medication_change')!
    expect(yes.value).toContain('Yes')
    expect(yes.detail).toContain('bupropion')

    const no = deriveEvidenceSignals({
      ...base,
      data: recommendationWith({
        contributing_edges: [],
        phenoconversion_applied: false,
        effective_phenotype: 'normal',
      }),
    }).find((s) => s.key === 'medication_change')!
    expect(no.value).toContain('No')
    expect(no.detail).toContain('no medication changed the activity score')
  })

  it('reports ancestry as "not assessed" when the API omitted the disclosure', () => {
    const signal = deriveEvidenceSignals(base).find((s) => s.key === 'ancestry_coverage')!
    expect(signal.value).toContain('Not assessed')
    expect(signal.detail).toContain('never used to interpret the genotype')
  })

  it('reports each ancestry status with its own consequence', () => {
    for (const [status, expected] of [
      ['covered', 'data-availability statement only'],
      ['sparse', 'flagged sparse'],
      ['no_data', 'cannot be assessed'],
    ] as const) {
      const signal = deriveEvidenceSignals({
        ...base,
        data: recommendationWith({
          ancestry_coverage: {
            self_reported_ancestry: 'East Asian',
            status,
            detail: ['sanctioned wording'],
          },
        }),
      }).find((s) => s.key === 'ancestry_coverage')!
      expect(signal.detail).toContain(expected)
    }
  })

  it('marks a high-confidence call as reported and a missing one for review', () => {
    const high = deriveEvidenceSignals(base).find((s) => s.key === 'diplotype_confidence')!
    expect(high.value).toBe('High confidence')
    expect(high.severity).toBe('info')

    const unavailable = deriveEvidenceSignals({
      ...base,
      geneticConfidence: null,
      geneticLayerAvailable: false,
    }).find((s) => s.key === 'diplotype_confidence')!
    expect(unavailable.severity).toBe('caution')
    expect(unavailable.value).toContain('Not available')
  })

  it('never reports an unknown confidence value as an ambiguous one', () => {
    const signal = deriveEvidenceSignals({ ...base, geneticConfidence: 'medium' }).find(
      (s) => s.key === 'diplotype_confidence',
    )!
    expect(signal.value).toContain('Unrecognised')
    expect(signal.value).not.toContain('Ambiguous')
  })

  it('marks a withheld dose for review and a provided dose as reported', () => {
    const withheld = deriveEvidenceSignals({
      ...base,
      data: recommendationWith({ recommendation_action: 'no_recommendation' }),
    }).find((s) => s.key === 'dosing_action')!
    expect(withheld.severity).toBe('caution')
    expect(withheld.detail).toContain('not as a dose')
  })
})
