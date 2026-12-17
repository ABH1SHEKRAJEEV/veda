"""
Phenoconversion Engine.

Applies medication-driven activity-score adjustments on top of the genetic
(base) phenotype, per DATA_MODEL_ADDENDUM.md §2:

    genetic activity score
        → apply interaction rule (from enzyme_interactions.csv
          phenotype_shift_rule column)
        → interaction-adjusted activity score
        → effective_phenotype (via same band lookup as the genetic call)

Core invariants (docs/ENGINEERING_RULES.md + audit findings):

  - Arithmetic applies to CYP2D6 ONLY. CYP2C19 and CYP2C9 have no
    CPIC-published activity-score-based phenoconversion rule; every CYP2C19
    row in enzyme_interactions.csv explicitly says NO PHENOTYPE SHIFT. Copying
    the CYP2D6 arithmetic onto those genes would violate audit finding D.
  - Weak inhibitors do NOT adjust the score (audit finding E) — disclosure
    only. A naive "any inhibitor shifts phenotype" implementation is the exact
    bug G4 guards against.
  - A drug marked BLOCKED-CONFLICTING in the seed data (terbinafine, audit
    finding C) must raise a hard error BEFORE any phenotype or recommendation
    is computed — never silently classified as strong or moderate (G12).
  - genetic_phenotype is never mutated; the effective phenotype is a separate
    output field (engineering rule 4).
  - The active medication list is treated as a SET of concurrent exposures:
    entries are de-duplicated (case-insensitively) and canonically ordered
    before any rule runs, so an interaction is never double-counted and the
    output — including every reasoning entry — is independent of the order the
    caller supplied.
  - An INDETERMINATE genetic phenotype (e.g. CYP2D6 *1/*22) is never banded
    into a definite effective phenotype: no effective phenotype can be derived
    from a genotype-derived category the reference data explicitly declines to
    define (engineering rules 2 and 15).
  - Only the documented INHIBITION rule is ever scored. `interaction_type` is
    not cosmetic: an inducer (or any other interaction type) has no sourced
    activity-score rule, so the inhibition arithmetic is never applied to it —
    doing so would invent a clinical rule (engineering rule 1).
  - The strong-inhibitor rule in the seed data is `activity_score = 0`, an
    outright assignment that does not depend on the prior value; it therefore
    applies even when the diplotype score is a range/undefined value (e.g.
    `*1/*1xN` '>2.25'). The moderate rule (`× 0.5`) does depend on the prior
    value and is skipped rather than guessed when that value is unknown.
  - A duplicate (drug, enzyme) reference row is never allowed to silently
    overwrite the earlier one: identical duplicates collapse to a single edge,
    while content-divergent duplicates hard-block as a source conflict.
  - Every result carries a typed `effective_state` (see EFFECTIVE_STATES).
    'resolved' means effective_phenotype is a definite sourced band —
    including the sourced determination that an interaction needs NO adjustment
    (weak inhibitors; CYP2C19's NO-PHENOTYPE-SHIFT rows) or that a drug has no
    interaction record for this gene at all. 'insufficient_data' means an
    interaction affecting the gene WAS identified but its effect cannot be
    resolved by any sourced rule (no rule for that interaction direction; or a
    value-dependent rule whose base activity score is unknown) — no definite
    effective phenotype is reported. 'indeterminate_genotype' means the
    genotype-derived phenotype is itself indeterminate. No downstream
    component may compose a dosing action from a non-'resolved' state.
  - Every output carries a reasoning_path citing the specific seed row(s)
    (engineering rule 3) plus a closing genetic → effective transformation
    summary recording the arithmetic result.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ConflictingSourceDataError(Exception):
    """
    Raised when a medication's interaction strength is disputed across
    sources and has not been adjudicated (seed row marked BLOCKED-CONFLICTING).

    Per G12 and audit finding C: this must surface as an explicit
    conflict-disclosure error — the interaction cannot be scored until
    resolved. Never silently select either classification.
    """

    def __init__(self, drug_name: str, source_citation: str) -> None:
        self.drug_name = drug_name
        self.source_citation = source_citation
        super().__init__(
            f"{drug_name}'s interaction strength is disputed across sources "
            f"and has not been adjudicated. This interaction cannot be scored "
            f"until resolved."
        )


# ---------------------------------------------------------------------------
# Clinical state vocabulary (typed states)
# ---------------------------------------------------------------------------
# Every result reports exactly one of these. They are the machine-readable
# answer to "is the reported effective phenotype a definite, sourced band?" —
# callers must not have to parse warning prose to tell them apart, and no
# downstream component may compose confident dosing output from a non-'resolved'
# state (engineering rules 2 and 15; PRD: "degrades gracefully to an explicit
# 'unsupported / insufficient data' state").

#: A definite effective phenotype was derived from sourced rules — including the
#: sourced determination that an interaction requires NO adjustment (CPIC's
#: weak-inhibitor rule; CYP2C19's NO-PHENOTYPE-SHIFT rows).
EFFECTIVE_STATE_RESOLVED = "resolved"

#: An interaction affecting this gene was identified but its effect cannot be
#: resolved with the sourced rules — either the interaction direction has no
#: sourced phenotype-shift rule, or the rule depends on a base activity score
#: that is unknown (range/undefined). There is NO definite effective phenotype.
EFFECTIVE_STATE_INSUFFICIENT_DATA = "insufficient_data"

#: The genotype-derived phenotype is itself indeterminate, so no activity-score
#: band exists to adjust.
EFFECTIVE_STATE_INDETERMINATE_GENOTYPE = "indeterminate_genotype"

EFFECTIVE_STATES = (
    EFFECTIVE_STATE_RESOLVED,
    EFFECTIVE_STATE_INSUFFICIENT_DATA,
    EFFECTIVE_STATE_INDETERMINATE_GENOTYPE,
)

#: Canonical `effective_phenotype` value when no definite band exists.
#: 'indeterminate' is the project's sourced not-a-phenotype term
#: (DATABASE_SCHEMA.md reconciliation note; the cpic_guidelines.csv
#: CYP2D6/codeine/indeterminate row reads "Do not assign a phenotype or dosing
#: action."). Reusing it keeps `effective_phenotype` a string while refusing to
#: pass the unadjusted genetic value off as the medication-adjusted one
#: (engineering rule 4).
UNRESOLVED_PHENOTYPE = "indeterminate"


def effective_state_is_actionable(state: str) -> bool:
    """True only when a definite effective phenotype may drive a dosing action."""
    return state == EFFECTIVE_STATE_RESOLVED


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EnzymeInteractionRow:
    """One enzyme_interactions.csv seed row."""

    drug_name: str
    enzyme: str
    interaction_type: str
    strength: str  # 'strong' | 'moderate' | 'weak' | 'BLOCKED-CONFLICTING'
    phenotype_shift_rule: str
    source_citation: str
    row_id: str = ""

    @property
    def is_blocked_conflicting(self) -> bool:
        return "BLOCKED" in self.strength.upper()

    @property
    def reasoning_label(self) -> str:
        """Citation for the reasoning trace.

        The row id alone is NOT auditable for a polypharmacy regimen: a reader
        of the trace must be able to see WHICH medication and WHICH enzyme the
        cited row describes without cross-referencing the CSV (docs/ENGINEERING_RULES.md Rule
        #3). The stable row id is retained as the citation anchor.
        """
        if self.row_id:
            return (
                f"enzyme_interaction_reference row id: {self.row_id} "
                f"(drug={self.drug_name}, enzyme={self.enzyme}, "
                f"type={self.interaction_type}, strength={self.strength})"
            )
        return (
            f"enzyme_interaction_reference seed data: "
            f"drug={self.drug_name}, enzyme={self.enzyme}, "
            f"strength={self.strength}, source={self.source_citation}"
        )


@dataclass
class ContributingEdge:
    """One medication that actually moved the activity score."""

    drug: str
    interaction_type: str
    strength: str
    source_citation: str = ""
    #: Stable citation anchor for the seed row that produced this edge, used by
    #: the recommendation composer's structured `evidence_sources`. Deliberately
    #: NOT part of `to_dict()`: the item shape of `contributing_edges` is a
    #: GOLDEN_CASES.md contract (G2/G3 assert it exactly) and must not change.
    row_id: str = ""

    def to_dict(self) -> dict:
        return {
            "drug": self.drug,
            "interaction_type": self.interaction_type,
            "strength": self.strength,
        }


@dataclass
class PhenoconversionResult:
    """
    Result of applying active medications to a genetic phenotype.

    genetic_phenotype is echoed unchanged; effective_phenotype is the
    medication-adjusted value (engineering rule 4: separate, never merged).
    """

    gene: str
    genetic_phenotype: str
    genetic_activity_score: Optional[float]
    effective_activity_score: Optional[float]
    effective_phenotype: str
    phenoconversion_applied: bool
    #: Typed clinical state — one of EFFECTIVE_STATES. 'resolved' means
    #: effective_phenotype is a definite sourced band. Any other value means it
    #: is NOT, and UNRESOLVED_PHENOTYPE ('indeterminate') is reported instead so
    #: the unadjusted genetic value is never passed off as the adjusted one.
    #: `phenoconversion_applied` is False for every non-'resolved' state: it
    #: describes the REPORTED effective phenotype, and there is none.
    effective_state: str = EFFECTIVE_STATE_RESOLVED
    #: Human-readable reasons no definite effective phenotype could be derived.
    #: Empty exactly when `effective_state == 'resolved'`.
    unresolved_reasons: List[str] = field(default_factory=list)
    contributing_edges: List[ContributingEdge] = field(default_factory=list)
    # Sourced rows that were FOUND and disclosed but never counted as applied
    # phenoconversion: CYP2D6 weak inhibitors (audit finding E) and the
    # CYP2C19/CYP2C9 NO-PHENOTYPE-SHIFT rows (audit finding D). Recording the
    # latter here is what puts them into the composer's `evidence_sources`; see
    # the note on that branch in `apply_phenoconversion`.
    disclosure_only_edges: List[ContributingEdge] = field(default_factory=list)
    # CYP2C19/CYP2C9-style interactions: surfaced as warnings, never scored.
    interaction_warnings: List[str] = field(default_factory=list)
    reasoning_path: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Activity-score bands (CYP2D6, CPIC 2021 — DATA_MODEL_ADDENDUM.md §2)
# ---------------------------------------------------------------------------

# Band lookup: 0 → poor; 0 < AS < 1.25 → intermediate;
# 1.25 ≤ AS ≤ 2.25 → normal; > 2.25 → ultrarapid.
def score_to_band(score: float) -> str:
    """Map a numeric CYP2D6 activity score to its CPIC 2021 phenotype band."""
    if score == 0:
        return "poor"
    if 0 < score < 1.25:
        return "intermediate"
    if 1.25 <= score <= 2.25:
        return "normal"
    return "ultrarapid"  # score > 2.25


def _fmt_score(value: Optional[float]) -> str:
    """Render an activity score for the reasoning trace. A range/absent score
    renders as 'undefined' — it is never coerced to a number (docs/ENGINEERING_RULES.md
    Rule #15)."""
    return "undefined" if value is None else f"{value:g}"


# ---------------------------------------------------------------------------
# Seed data loading
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "enzyme_interactions.csv"

_CSV_OVERRIDE = os.environ.get("VEDA_ENZYME_INTERACTIONS_CSV")
if _CSV_OVERRIDE:
    _CSV_PATH = Path(_CSV_OVERRIDE)

_INTERACTIONS_CACHE: Optional[Dict[Tuple[str, str], EnzymeInteractionRow]] = None

# (drug_lower, enzyme_upper) keys that appear more than once in the reference
# table with genuinely different content. A later row is not more authoritative
# than an earlier one, so such a key must never be resolved by dict-overwrite —
# a request that touches it is hard-blocked with the conflict-disclosure error.
_CONFLICTED_INTERACTION_KEYS: set = set()


def _row_identity(row: EnzymeInteractionRow) -> Tuple[str, str, str, str]:
    """
    Content identity used for duplicate-row detection.

    `source_citation` is deliberately excluded: the same rule restated by a
    second independent source is corroboration, not a conflict.
    """
    return (
        row.enzyme.strip().upper(),
        row.interaction_type.strip().lower(),
        row.strength.strip().lower(),
        row.phenotype_shift_rule.strip(),
    )


def _load_interactions() -> Dict[Tuple[str, str], EnzymeInteractionRow]:
    """
    Load enzyme_interactions.csv keyed by (drug_lower, enzyme_upper).

    Duplicate keys are resolved explicitly rather than left to dict-overwrite
    (which would silently drop a row — engineering rule 1): byte-identical
    duplicates collapse to one edge and change no meaning; content-divergent
    duplicates are recorded in `_CONFLICTED_INTERACTION_KEYS` and hard-block at
    query time instead of arbitrarily choosing one of the two rows.
    """
    global _CONFLICTED_INTERACTION_KEYS
    rows: Dict[Tuple[str, str], EnzymeInteractionRow] = {}
    conflicted: set = set()
    with open(_CSV_PATH, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for i, r in enumerate(reader):
            row = EnzymeInteractionRow(
                drug_name=r["drug_name"].strip(),
                enzyme=r["enzyme"].strip(),
                interaction_type=r["interaction_type"].strip(),
                strength=r["strength"].strip(),
                phenotype_shift_rule=r["phenotype_shift_rule"].strip(),
                source_citation=r["source_citation"].strip(),
                row_id=str(i + 1),
            )
            key = (row.drug_name.lower(), row.enzyme.upper())
            existing = rows.get(key)
            if existing is None:
                rows[key] = row
                continue
            if _row_identity(existing) != _row_identity(row):
                conflicted.add(key)
    _CONFLICTED_INTERACTION_KEYS = conflicted
    return rows


def _get_interactions() -> Dict[Tuple[str, str], EnzymeInteractionRow]:
    global _INTERACTIONS_CACHE
    if _INTERACTIONS_CACHE is None:
        _INTERACTIONS_CACHE = _load_interactions()
    return _INTERACTIONS_CACHE


def known_enzymes() -> List[str]:
    """Whitelist of enzyme/gene symbols present in the interaction reference
    table (engineering rule 8: server-side whitelist validation)."""
    return sorted({enzyme for _, enzyme in _get_interactions().keys()})


def known_medications_for_enzyme(enzyme: str) -> set:
    """Lowercase medication whitelist for a given enzyme/gene, derived from
    the enzyme_interaction_reference table. Used by routers to reject unknown
    medication names before any business logic runs."""
    enzyme_upper = enzyme.strip().upper()
    return {
        drug.lower()
        for drug, enz in _get_interactions().keys()
        if enz == enzyme_upper
    }


def conflicted_interaction_keys() -> set:
    """
    (drug_lower, enzyme_upper) keys whose reference rows disagree with each
    other. Exposed for the reference-integrity tests; empty for a
    well-formed reference table.
    """
    _get_interactions()
    return set(_CONFLICTED_INTERACTION_KEYS)


def reset_caches() -> None:
    """Reset module caches (used by tests to force a fresh CSV load)."""
    global _INTERACTIONS_CACHE, _CONFLICTED_INTERACTION_KEYS
    _INTERACTIONS_CACHE = None
    _CONFLICTED_INTERACTION_KEYS = set()


# ---------------------------------------------------------------------------
# Rule evaluation
# ---------------------------------------------------------------------------

# Activity-score adjustment per strength, per the phenotype_shift_rule column:
#   strong   → activity_score = 0                       (CPIC 2021)
#   moderate → activity_score = activity_score × 0.5    (CPIC 2021)
#   weak     → NO adjustment — disclosure only          (audit finding E)
_STRONG_MULTIPLIER = 0.0
_MODERATE_MULTIPLIER = 0.5


def _classify_strength(strength: str) -> str:
    s = strength.strip().lower()
    if s == "strong":
        return "strong"
    if s == "moderate":
        return "moderate"
    if s == "weak":
        return "weak"
    # BLOCKED-CONFLICTING or anything else unrecognised → must not be scored.
    return "blocked"


def apply_phenoconversion(
    gene: str,
    genetic_phenotype: str,
    genetic_activity_score: Optional[float],
    active_medications: List[str],
) -> PhenoconversionResult:
    """
    Apply the active medication list to a genetic phenotype.

    Parameters
    ----------
    gene : str
        Gene symbol (e.g. 'CYP2D6').
    genetic_phenotype : str
        Base phenotype derived from genotype alone — never modified here.
    genetic_activity_score : float or None
        Numeric activity score for the diplotype. None denotes a range-valued
        score (e.g. '>2.25') or an absent one. The strong-inhibitor rule is an
        assignment (`activity_score = 0`) and therefore needs no prior value,
        so it applies regardless; the moderate rule (`× 0.5`) operates on the
        prior value and is skipped rather than guessed when that value is None.
    active_medications : list of str
        Co-administered drugs. Order does not matter: the list is treated as a
        SET of concurrent exposures and every applied rule is order-independent.

    Raises
    ------
    ConflictingSourceDataError
        If any active medication is marked BLOCKED-CONFLICTING for this gene, or
        if its (drug, enzyme) reference key carries content-divergent duplicate
        rows. Raised before any phenotype computation (G12).
    """
    gene_upper = gene.strip().upper()
    interactions = _get_interactions()

    # --- Canonicalise the active medication list ---------------------------
    # The list describes a SET of concurrent exposures, not a sequence of
    # doses:
    #   * A repeated entry is the same single exposure. Applying the sourced
    #     rule once per entry would double-count the interaction and invent an
    #     arithmetic step no source defines (engineering rule 1) — e.g. a
    #     moderate inhibitor listed twice must NOT halve the activity score
    #     twice. De-duplication is case-insensitive (the reference lookup is).
    #   * Ordering is canonicalised (sorted by the reference row's own
    #     drug_name, falling back to the lowercased input for drugs with no
    #     row for this enzyme) so that every downstream list —
    #     contributing_edges, disclosure_only_edges, interaction_warnings and
    #     reasoning_path — is deterministic and independent of the order the
    #     caller happened to supply.
    deduped: List[str] = []
    seen_keys: set = set()
    for med in active_medications:
        key = med.strip().lower()
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(med)

    def _order_key(med: str) -> str:
        row = interactions.get((med.strip().lower(), gene_upper))
        return row.drug_name.lower() if row is not None else med.strip().lower()

    ordered_medications: List[str] = sorted(deduped, key=_order_key)

    # --- Pass 0: hard block on disputed sources BEFORE any computation (G12) ---
    # Two distinct conflict shapes are refused here rather than resolved:
    #   * a seed row explicitly marked BLOCKED-CONFLICTING (terbinafine), and
    #   * a (drug, enzyme) key carrying two content-divergent reference rows,
    #     which must never be settled by dict-overwrite.
    conflicted_keys = conflicted_interaction_keys()
    for med in ordered_medications:
        key = (med.strip().lower(), gene_upper)
        row = interactions.get(key)
        if row is not None and row.is_blocked_conflicting:
            raise ConflictingSourceDataError(
                drug_name=row.drug_name,
                source_citation=row.source_citation,
            )
        if key in conflicted_keys:
            raise ConflictingSourceDataError(
                drug_name=row.drug_name if row is not None else med.strip(),
                source_citation="",
            )

    reasoning: List[str] = []
    contributing: List[ContributingEdge] = []
    disclosure_only: List[ContributingEdge] = []
    warnings: List[str] = []

    score = genetic_activity_score

    # --- Indeterminate genetic phenotype: never band it into a definite one ---
    # An explicitly indeterminate genotype-derived category (e.g. CYP2D6
    # *1/*22) has no defined activity-score band in the reference data. Deriving
    # an 'effective' band from it — or from a numeric score supplied alongside
    # it — would manufacture a certainty the source explicitly declines to
    # provide (engineering rules 2 and 15). The genetic category is echoed
    # unchanged and every active medication is disclosed, but nothing is scored.
    if genetic_phenotype.strip().lower().startswith("indeterminate"):
        for med in ordered_medications:
            row = interactions.get((med.strip().lower(), gene_upper))
            if row is None:
                warnings.append(
                    f"No sourced enzyme_interaction_reference row for '{med}' and "
                    f"{gene_upper}; no adjustment applied."
                )
                reasoning.append(
                    f"no enzyme_interaction_reference row for drug={med}, "
                    f"enzyme={gene_upper} — no adjustment"
                )
                continue
            warnings.append(
                f"{row.drug_name} ({row.strength} {row.enzyme} "
                f"{row.interaction_type}) identified, but the genetic phenotype "
                f"is '{genetic_phenotype}' — no effective phenotype can be "
                f"derived from an indeterminate genotype-derived phenotype."
            )
            reasoning.append(
                f"{row.reasoning_label} — identified but NOT scored: "
                f"genetic phenotype is indeterminate"
            )
        reasoning.append(
            f"phenoconversion result: gene={gene_upper}, "
            f"genetic_phenotype={genetic_phenotype} (preserved unchanged), "
            f"genetic_activity_score={_fmt_score(genetic_activity_score)}, "
            f"effective_state={EFFECTIVE_STATE_INDETERMINATE_GENOTYPE}, "
            f"effective_activity_score=undefined, "
            f"effective_phenotype={genetic_phenotype} (indeterminate — "
            f"no band computed), phenoconversion_applied=false"
        )
        return PhenoconversionResult(
            gene=gene_upper,
            genetic_phenotype=genetic_phenotype,
            genetic_activity_score=genetic_activity_score,
            effective_activity_score=None,
            effective_phenotype=genetic_phenotype,
            phenoconversion_applied=False,
            effective_state=EFFECTIVE_STATE_INDETERMINATE_GENOTYPE,
            unresolved_reasons=[
                "genotype-derived phenotype is indeterminate; no activity-score "
                "band exists to adjust"
            ],
            contributing_edges=[],
            disclosure_only_edges=[],
            interaction_warnings=warnings,
            reasoning_path=reasoning,
        )

    applied = False
    # Every interaction identified for this gene whose effect could NOT be
    # resolved by a sourced rule is recorded here. A non-empty list forces the
    # whole result to 'insufficient_data' (see the resolution step below).
    unresolved: List[str] = []

    for med in ordered_medications:
        row = interactions.get((med.strip().lower(), gene_upper))
        if row is None:
            # No sourced interaction row → disclose, never invent a rule
            # (engineering rule 1).
            warnings.append(
                f"No sourced enzyme_interaction_reference row for '{med}' and "
                f"{gene_upper}; no adjustment applied."
            )
            reasoning.append(
                f"no enzyme_interaction_reference row for drug={med}, "
                f"enzyme={gene_upper} — no adjustment"
            )
            continue

        strength_class = _classify_strength(row.strength)

        if strength_class == "blocked":
            # Defensive: pass 0 already raised; unreachable in practice.
            raise ConflictingSourceDataError(
                drug_name=row.drug_name, source_citation=row.source_citation
            )

        if strength_class == "weak":
            # Audit finding E: weak inhibitors are disclosure-only.
            disclosure_only.append(
                ContributingEdge(
                    drug=row.drug_name,
                    interaction_type=row.interaction_type,
                    strength=row.strength,
                    source_citation=row.source_citation,
                    row_id=row.row_id,
                )
            )
            warnings.append(
                f"{row.drug_name} is a weak {row.enzyme} inhibitor — disclosed "
                f"per CPIC, but weak inhibitors do not adjust the activity "
                f"score (no phenotype shift)."
            )
            reasoning.append(
                f"{row.reasoning_label} — weak inhibitor: disclosure only, "
                f"no activity score adjustment (audit finding E)"
            )
            continue

        # --- Rule provenance guard: only the documented inhibition rule may
        # --- be scored. `interaction_type` is NOT cosmetic: the seeded
        # --- activity-score arithmetic is the CYP2D6 INHIBITOR rule, and no
        # --- sourced rule exists for an inducer (ARCHITECTURE.md treats
        # --- induction separately). Applying the inhibition arithmetic to a
        # --- non-inhibitor row would invent a clinical rule (docs/ENGINEERING_RULES.md Rule
        # --- #1), so it is disclosed and never scored.
        if row.interaction_type.strip().lower() != "inhibitor":
            reason = (
                f"{row.drug_name} is a {row.strength} {row.interaction_type} of "
                f"{row.enzyme} with no sourced phenotype-shift rule for that "
                f"interaction direction"
            )
            unresolved.append(reason)
            warnings.append(
                f"{reason} — the interaction cannot be resolved, so no "
                f"definite effective phenotype can be reported."
            )
            reasoning.append(
                f"{row.reasoning_label} — interaction_type="
                f"'{row.interaction_type}' has no sourced phenotype-shift rule; "
                f"UNRESOLVED (not scored, and not assumed to be a no-op)"
            )
            continue

        if gene_upper != "CYP2D6":
            # Audit finding D: no CPIC-established phenoconversion algorithm
            # for CYP2C19/CYP2C9 — surface as warning only, never score.
            #
            # The row is still RECORDED as a disclosure-only edge. It is a
            # sourced row that was found, disclosed, and deliberately NOT
            # scored — the same category as a CYP2D6 weak inhibitor, which is
            # already recorded this way. Omitting it here lost the structured
            # provenance and caused two reader-visible defects:
            #
            #   1. `evidence_sources` is built from contributing_edges +
            #      disclosure_only_edges, and it is the ONLY field a consumer is
            #      allowed to read (the UI must never attribute a clinical
            #      relationship by substring-matching the warning prose). With
            #      no row present, a consumer could not distinguish "a sourced
            #      row was found and disclosed" from "no row exists" — the UI
            #      reported esomeprazole/omeprazole (a strong CYP2C19 inhibitor
            #      and an FDA boxed-warning pair with clopidogrel) as "the API
            #      returned no interaction row".
            #   2. The closing no-op line below then asserted "no active
            #      medication has a sourced enzyme_interaction_reference row for
            #      {gene}", directly contradicting the per-drug entries above it
            #      in the very same trace.
            #
            # Recording the edge changes no clinical output: `effective_state`
            # stays 'resolved', `applied` stays False and the effective
            # phenotype is untouched. It only makes the provenance complete and
            # internally consistent.
            disclosure_only.append(
                ContributingEdge(
                    drug=row.drug_name,
                    interaction_type=row.interaction_type,
                    strength=row.strength,
                    source_citation=row.source_citation,
                    row_id=row.row_id,
                )
            )
            warnings.append(
                f"{row.drug_name} is a {row.strength} {row.enzyme} inhibitor. "
                f"{gene_upper} has no CPIC-established phenoconversion "
                f"algorithm; no phenotype shift applied. Reviewed as an "
                f"interaction warning only."
            )
            reasoning.append(
                f"{row.reasoning_label} — NO PHENOTYPE SHIFT for {gene_upper} "
                f"(no CPIC-established phenoconversion algorithm; audit finding D)"
            )
            continue

        # --- CYP2D6 arithmetic path ---
        if strength_class == "strong":
            # The seeded strong-inhibitor rule is `activity_score = 0` — an
            # outright assignment of the score, not an operation on the prior
            # value. It is therefore well-defined even when the diplotype score
            # is a range/undefined value (e.g. *1/*1xN '>2.25'): the inhibited
            # metabolizer is poor regardless of the pre-existing activity.
            score = _STRONG_MULTIPLIER
            applied = True
            contributing.append(
                ContributingEdge(
                    drug=row.drug_name,
                    interaction_type=row.interaction_type,
                    strength=row.strength,
                    source_citation=row.source_citation,
                    row_id=row.row_id,
                )
            )
            reasoning.append(
                f"{row.reasoning_label} — rule applied: "
                f"activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)"
            )
            continue

        # --- moderate: `activity_score = activity_score × 0.5` operates ON the
        # --- prior value, so it cannot be applied to an unknown score. Skip and
        # --- disclose rather than guess (engineering rule 15).
        if score is None:
            reason = (
                f"{row.drug_name}'s {row.strength} inhibition of {row.enzyme} "
                f"cannot be quantified because the base activity score is a "
                f"range/undefined value"
            )
            unresolved.append(reason)
            warnings.append(
                f"{reason} — no numeric adjustment can be applied without "
                f"guessing, so no definite effective phenotype can be reported."
            )
            reasoning.append(
                f"{row.reasoning_label} — activity score not numeric; "
                f"adjustment cannot be resolved rather than guessed"
            )
            continue

        score = score * _MODERATE_MULTIPLIER
        applied = True
        contributing.append(
            ContributingEdge(
                drug=row.drug_name,
                interaction_type=row.interaction_type,
                strength=row.strength,
                source_citation=row.source_citation,
                row_id=row.row_id,
            )
        )
        reasoning.append(
            f"{row.reasoning_label} — rule applied: activity_score = "
            f"activity_score × 0.5 (moderate CYP2D6 inhibitor rule, CPIC 2021)"
        )

    # --- Resolve the clinical state ---------------------------------------
    # Any interaction whose effect could not be resolved by a sourced rule makes
    # the whole result unresolvable. Reporting a definite band — or the
    # unadjusted genetic band under the label 'effective_phenotype' — would
    # manufacture certainty the evidence does not support and would let a
    # confident dosing action be derived from an unresolved interaction
    # (engineering rules 2 and 4/#15; PRD 'insufficient data' state).
    if unresolved:
        effective_state = EFFECTIVE_STATE_INSUFFICIENT_DATA
        effective_score = None
        effective_phenotype = UNRESOLVED_PHENOTYPE
        applied = False
        contributing = []
    else:
        effective_state = EFFECTIVE_STATE_RESOLVED
        effective_score = score
        effective_phenotype = (
            score_to_band(effective_score)
            if effective_score is not None
            else genetic_phenotype
        )
        if (
            genetic_phenotype == "ultrarapid"
            and not applied
            and genetic_activity_score is None
        ):
            # Genetic ultrarapid from a range score with no interaction that had
            # to be resolved: no arithmetic happened, so the effective phenotype
            # equals the genetic one by definition.
            effective_phenotype = genetic_phenotype

    # --- Explicit no-op statement: when no active medication has
    # --- any sourced interaction record for this gene, the trace must say so
    # --- outright rather than leaving the reader to infer it from
    # --- `phenoconversion_applied=false`.
    if not contributing and not disclosure_only and not unresolved:
        reasoning.append(
            f"no active medication has a sourced enzyme_interaction_reference "
            f"row for {gene_upper}; no medication adjustment applies and the "
            f"effective phenotype is the genetic phenotype"
        )

    # --- Transformation summary (engineering rule 3) ------------------------
    # The per-drug entries above record WHICH sourced rule ran; this closing
    # entry records the RESULT — typed state, arithmetic and band — so the
    # genetic → effective transformation is auditable end-to-end without
    # re-deriving it, and the genetic phenotype is re-stated as preserved
    # (engineering rule 4).
    reasoning.append(
        f"phenoconversion result: gene={gene_upper}, "
        f"genetic_phenotype={genetic_phenotype} (preserved unchanged), "
        f"genetic_activity_score={_fmt_score(genetic_activity_score)}, "
        f"effective_state={effective_state}, "
        f"effective_activity_score={_fmt_score(effective_score)}, "
        f"effective_phenotype={effective_phenotype}, "
        f"phenoconversion_applied={str(applied).lower()}"
    )
    if unresolved:
        plural = "s" if len(unresolved) != 1 else ""
        reasoning.append(
            f"phenoconversion state: {EFFECTIVE_STATE_INSUFFICIENT_DATA} — no "
            f"definite effective phenotype could be derived "
            f"({len(unresolved)} unresolved interaction{plural}); a dosing "
            f"action MUST NOT be composed from this state. Reasons: "
            + "; ".join(unresolved)
        )

    return PhenoconversionResult(
        gene=gene_upper,
        genetic_phenotype=genetic_phenotype,
        genetic_activity_score=genetic_activity_score,
        effective_activity_score=effective_score,
        effective_phenotype=effective_phenotype,
        phenoconversion_applied=applied,
        effective_state=effective_state,
        unresolved_reasons=unresolved,
        contributing_edges=contributing,
        disclosure_only_edges=disclosure_only,
        interaction_warnings=warnings,
        reasoning_path=reasoning,
    )
