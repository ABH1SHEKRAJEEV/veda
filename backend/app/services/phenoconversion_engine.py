"""
Phenoconversion Engine.

Applies medication-driven activity-score adjustments on top of the genetic
(base) phenotype, per DATA_MODEL_ADDENDUM.md §2:

    genetic activity score
        → apply interaction rule (from enzyme_interactions.csv
          phenotype_shift_rule column)
        → interaction-adjusted activity score
        → effective_phenotype (via same band lookup as the genetic call)

Core invariants (AGENTS.md + audit findings):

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
    output field (AGENTS.md Rule #4).
  - Every output carries a reasoning_path citing the specific seed row(s)
    (AGENTS.md Rule #3).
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
        if self.row_id:
            return f"enzyme_interaction_reference row id: {self.row_id}"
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
    medication-adjusted value (AGENTS.md Rule #4: separate, never merged).
    """

    gene: str
    genetic_phenotype: str
    genetic_activity_score: Optional[float]
    effective_activity_score: Optional[float]
    effective_phenotype: str
    phenoconversion_applied: bool
    contributing_edges: List[ContributingEdge] = field(default_factory=list)
    # Weak inhibitors are disclosed but never counted as applied phenoconversion.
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


# ---------------------------------------------------------------------------
# Seed data loading
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "enzyme_interactions.csv"

_CSV_OVERRIDE = os.environ.get("VEDA_ENZYME_INTERACTIONS_CSV")
if _CSV_OVERRIDE:
    _CSV_PATH = Path(_CSV_OVERRIDE)

_INTERACTIONS_CACHE: Optional[Dict[Tuple[str, str], EnzymeInteractionRow]] = None


def _load_interactions() -> Dict[Tuple[str, str], EnzymeInteractionRow]:
    """Load enzyme_interactions.csv keyed by (drug_lower, enzyme_upper)."""
    rows: Dict[Tuple[str, str], EnzymeInteractionRow] = {}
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
            rows[(row.drug_name.lower(), row.enzyme.upper())] = row
    return rows


def _get_interactions() -> Dict[Tuple[str, str], EnzymeInteractionRow]:
    global _INTERACTIONS_CACHE
    if _INTERACTIONS_CACHE is None:
        _INTERACTIONS_CACHE = _load_interactions()
    return _INTERACTIONS_CACHE


def reset_caches() -> None:
    """Reset module caches (used by tests to force a fresh CSV load)."""
    global _INTERACTIONS_CACHE
    _INTERACTIONS_CACHE = None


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
        Numeric activity score for the diplotype. Required for CYP2D6
        arithmetic; None (e.g. range scores like '>2.25') blocks adjustment
        rather than guessing.
    active_medications : list of str
        Co-administered drugs. Order does not matter; strong and moderate
        rules are applied multiplicatively and are order-independent.

    Raises
    ------
    ConflictingSourceDataError
        If any active medication is marked BLOCKED-CONFLICTING for this gene.
        Raised before any phenotype computation (G12).
    """
    gene_upper = gene.strip().upper()
    interactions = _get_interactions()

    # --- Pass 0: hard block on disputed sources BEFORE any computation (G12) ---
    for med in active_medications:
        row = interactions.get((med.strip().lower(), gene_upper))
        if row is not None and row.is_blocked_conflicting:
            raise ConflictingSourceDataError(
                drug_name=row.drug_name,
                source_citation=row.source_citation,
            )

    reasoning: List[str] = []
    contributing: List[ContributingEdge] = []
    disclosure_only: List[ContributingEdge] = []
    warnings: List[str] = []

    score = genetic_activity_score
    score_adjustable = score is not None  # range/absent scores are never adjusted

    applied = False

    for med in active_medications:
        row = interactions.get((med.strip().lower(), gene_upper))
        if row is None:
            # No sourced interaction row → disclose, never invent a rule
            # (AGENTS.md Rule #1).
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

        if gene_upper != "CYP2D6":
            # Audit finding D: no CPIC-established phenoconversion algorithm
            # for CYP2C19/CYP2C9 — surface as warning only, never score.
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
        if not score_adjustable:
            warnings.append(
                f"{row.drug_name} interaction identified but the diplotype "
                f"activity score is a range/undefined value; no numeric "
                f"adjustment can be applied without guessing."
            )
            reasoning.append(
                f"{row.reasoning_label} — activity score not numeric; "
                f"adjustment skipped rather than guessed"
            )
            continue

        if strength_class == "strong":
            score = score * _STRONG_MULTIPLIER if score is not None else 0.0
        else:  # moderate
            score = score * _MODERATE_MULTIPLIER

        applied = True
        contributing.append(
            ContributingEdge(
                drug=row.drug_name,
                interaction_type=row.interaction_type,
                strength=row.strength,
                source_citation=row.source_citation,
            )
        )
        rule_text = (
            "activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)"
            if strength_class == "strong"
            else "activity_score = activity_score × 0.5 (moderate CYP2D6 inhibitor rule, CPIC 2021)"
        )
        reasoning.append(f"{row.reasoning_label} — rule applied: {rule_text}")

    effective_score = score
    effective_phenotype = (
        score_to_band(effective_score) if effective_score is not None else genetic_phenotype
    )

    if genetic_phenotype == "ultrarapid" and not applied and genetic_activity_score is None:
        # Genetic ultrarapid from a range score: no arithmetic happened, so the
        # effective phenotype equals the genetic one by definition.
        effective_phenotype = genetic_phenotype

    return PhenoconversionResult(
        gene=gene_upper,
        genetic_phenotype=genetic_phenotype,
        genetic_activity_score=genetic_activity_score,
        effective_activity_score=effective_score,
        effective_phenotype=effective_phenotype,
        phenoconversion_applied=applied,
        contributing_edges=contributing,
        disclosure_only_edges=disclosure_only,
        interaction_warnings=warnings,
        reasoning_path=reasoning,
    )
