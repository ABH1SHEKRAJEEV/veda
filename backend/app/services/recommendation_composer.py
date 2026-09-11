"""
Recommendation Composer.

Composes the final dosing recommendation from the EFFECTIVE phenotype
(medication-adjusted), never the genetic phenotype (GOLDEN_CASES.md G2:
"recommendation is composed from effective_phenotype, never
genetic_phenotype").

Core invariants:

  - Hard-block (AGENTS.md Rule #2, addendum §1): an ambiguity with
    recommendation_action='no_recommendation' (ambiguity_type
    'indeterminate', e.g. CYP2D6 *1/*22) blocks ALL dosing output regardless
    of anything else. The recommendation field is None — no dosing text is
    returned under any circumstances (G5).
  - Guideline lookup uses (gene, target_drug, effective_phenotype) against
    cpic_guidelines.csv. No rule is ever invented (AGENTS.md Rule #1) — a
    missing guideline row yields 'unsupported', not a guessed recommendation.
  - Every reasoning_path entry carries source_class alongside the row
    reference (addendum §4) so clinician-facing traces can distinguish CPIC's
    own recommendations from VEDA-computed arithmetic.
  - confidence/evidence_level come from the guideline row (G3 expects
    evidence_level='Moderate' for the intermediate band).
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.services.diplotype_caller import AmbiguityInfo
from app.services.phenoconversion_engine import PhenoconversionResult

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GuidelineRow:
    """One cpic_guidelines.csv seed row."""

    gene: str
    drug_name: str
    metabolizer_phenotype: str
    indication: str
    recommendation: str
    evidence_level: str
    source_class: str
    source_citation: str
    row_id: str = ""

    @property
    def reasoning_label(self) -> str:
        if self.row_id:
            return (
                f"cpic_guideline row id: {self.row_id} "
                f"(source_class={self.source_class})"
            )
        return (
            f"cpic_guidelines seed data: gene={self.gene}, "
            f"drug={self.drug_name}, phenotype={self.metabolizer_phenotype} "
            f"(source_class={self.source_class})"
        )


@dataclass
class RecommendationResult:
    """
    Final composed output.

    For a hard-blocked (indeterminate) result: recommendation is None,
    recommendation_action='no_recommendation', and NO dosing text is present
    anywhere in the payload (G5 hard-block test).
    """

    genetic_phenotype: Optional[str]
    effective_phenotype: Optional[str]
    recommendation: Optional[str]  # None ⇒ no dosing text, by contract
    evidence_level: Optional[str]
    recommendation_action: str  # 'no_recommendation' | 'present_candidates_for_clinical_review' | 'recommendation_provided'
    is_ambiguous: bool = False
    ambiguity: Optional[AmbiguityInfo] = None
    phenoconversion_applied: bool = False
    contributing_edges: List[dict] = field(default_factory=list)
    # Structured interaction disclosures from the phenoconversion engine,
    # passed through unchanged (same shape as the /phenoconvert response).
    # Default empty for the hard-block/unsupported paths, which short-circuit
    # before medication processing or never reach a 200 response.
    interaction_warnings: List[str] = field(default_factory=list)
    unsupported: bool = False
    reasoning_path: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Seed data loading
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "cpic_guidelines.csv"

_CSV_OVERRIDE = os.environ.get("VEDA_CPIC_GUIDELINES_CSV")
if _CSV_OVERRIDE:
    _CSV_PATH = Path(_CSV_OVERRIDE)

_GUIDELINE_CACHE: Optional[Dict[Tuple[str, str, str], GuidelineRow]] = None


def _load_guidelines() -> Dict[Tuple[str, str, str], GuidelineRow]:
    """Load cpic_guidelines.csv keyed by (gene_upper, drug_lower, phenotype)."""
    rows: Dict[Tuple[str, str, str], GuidelineRow] = {}
    with open(_CSV_PATH, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for i, r in enumerate(reader):
            row = GuidelineRow(
                gene=r["gene"].strip(),
                drug_name=r["drug_name"].strip(),
                metabolizer_phenotype=r["metabolizer_phenotype"].strip(),
                indication=r["indication"].strip(),
                recommendation=r["recommendation"].strip(),
                evidence_level=r["evidence_level"].strip(),
                source_class=r["source_class"].strip(),
                source_citation=r["source_citation"].strip(),
                row_id=str(i + 1),
            )
            rows[(row.gene.upper(), row.drug_name.lower(), row.metabolizer_phenotype.lower())] = row
    return rows


def _get_guidelines() -> Dict[Tuple[str, str, str], GuidelineRow]:
    global _GUIDELINE_CACHE
    if _GUIDELINE_CACHE is None:
        _GUIDELINE_CACHE = _load_guidelines()
    return _GUIDELINE_CACHE


def reset_guideline_cache() -> None:
    """Reset the module cache (used by tests to force a fresh CSV load)."""
    global _GUIDELINE_CACHE
    _GUIDELINE_CACHE = None


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------


def compose_recommendation(
    gene: str,
    target_drug: str,
    genetic_phenotype: Optional[str],
    pheno: Optional[PhenoconversionResult],
    ambiguity: Optional[AmbiguityInfo],
    diplotype_reasoning: List[str],
    unsupported: bool = False,
) -> RecommendationResult:
    """
    Compose the final recommendation from the effective phenotype.

    Parameters
    ----------
    gene, target_drug : str
        Gene symbol and target drug name.
    genetic_phenotype : str or None
        Base phenotype from the diplotype caller (echoed unchanged).
    pheno : PhenoconversionResult or None
        Phenoconversion engine output (None when the pipeline short-circuited,
        e.g. hard-blocked before medication processing).
    ambiguity : AmbiguityInfo or None
        Structured ambiguity from the diplotype caller. A
        'no_recommendation' action hard-blocks all dosing output (G5).
    diplotype_reasoning : list of str
        Reasoning entries from the diplotype call (prepended to the trace).
    unsupported : bool
        True when the gene/diplotype/guideline combination has no sourced
        reference row → no recommendation can be composed.
    """
    gene_upper = gene.strip().upper()
    drug_lower = target_drug.strip().lower()

    reasoning: List[str] = list(diplotype_reasoning)

    # --- Hard block 1: unsupported gene/diplotype/guideline combination ---
    if unsupported:
        return RecommendationResult(
            genetic_phenotype=genetic_phenotype,
            effective_phenotype=None,
            recommendation=None,
            evidence_level=None,
            recommendation_action="no_recommendation",
            is_ambiguous=False,
            ambiguity=None,
            unsupported=True,
            reasoning_path=reasoning,
        )

    # --- Hard block 2: indeterminate ambiguity → never any dosing text (G5) ---
    if ambiguity is not None and ambiguity.recommendation_action == "no_recommendation":
        reasoning.append(
            "recommendation composer: hard-blocked — ambiguity_type="
            f"'{ambiguity.ambiguity_type}' mandates no_recommendation; "
            "no dosing output may be composed regardless of phenotype fields"
        )
        return RecommendationResult(
            genetic_phenotype=None,
            effective_phenotype=None,
            recommendation=None,
            evidence_level=None,
            recommendation_action="no_recommendation",
            is_ambiguous=True,
            ambiguity=ambiguity,
            phenoconversion_applied=False,
            contributing_edges=[],
            reasoning_path=reasoning,
        )

    if pheno is None:
        # Pipeline invariant violation — refuse rather than guess.
        raise ValueError(
            "compose_recommendation requires a PhenoconversionResult unless "
            "hard-blocked or unsupported"
        )

    # --- Effective phenotype is the ONLY input to guideline lookup (G2) ---
    effective_phenotype = pheno.effective_phenotype
    reasoning.extend(pheno.reasoning_path)

    key = (gene_upper, drug_lower, effective_phenotype.strip().lower())
    guideline = _get_guidelines().get(key)

    if guideline is None:
        # No sourced guideline row → 'unsupported', never a guessed
        # recommendation (AGENTS.md Rule #1).
        reasoning.append(
            f"cpic_guidelines: no row for gene={gene_upper}, drug={target_drug}, "
            f"phenotype={effective_phenotype} — no recommendation can be "
            f"composed without a sourced guideline row"
        )
        return RecommendationResult(
            genetic_phenotype=genetic_phenotype,
            effective_phenotype=effective_phenotype,
            recommendation=None,
            evidence_level=None,
            recommendation_action="no_recommendation",
            is_ambiguous=False,
            ambiguity=None,
            unsupported=True,
            reasoning_path=reasoning,
        )

    # --- Cited guideline row found (addendum §4: source_class in the trace) ---
    reasoning.append(
        f"{guideline.reasoning_label} — recommendation selected from "
        f"effective_phenotype='{effective_phenotype}'"
    )

    return RecommendationResult(
        genetic_phenotype=genetic_phenotype,
        effective_phenotype=effective_phenotype,
        recommendation=guideline.recommendation,
        evidence_level=guideline.evidence_level,
        recommendation_action="recommendation_provided",
        is_ambiguous=False,
        ambiguity=None,
        phenoconversion_applied=pheno.phenoconversion_applied,
        contributing_edges=[e.to_dict() for e in pheno.contributing_edges],
        interaction_warnings=list(pheno.interaction_warnings),
        unsupported=False,
        reasoning_path=reasoning,
    )
