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
from app.services.phenoconversion_engine import (
    EFFECTIVE_STATE_RESOLVED,
    PhenoconversionResult,
)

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
    # True when the phenoconversion engine reported a non-'resolved' clinical
    # state: an interaction was identified whose effect cannot be resolved with
    # the sourced rules, so no definite effective phenotype exists and no dosing
    # output may be composed (Prompt 4 safety boundary).
    insufficient_data: bool = False
    # True when a candidate_set ambiguity's candidates do NOT converge on a
    # single phenotype band consistent with the selected effective phenotype.
    # The candidate set is still presented, but no dosing text may be composed
    # (addendum §1 "never collapse to one"; Prompt 5 §4).
    candidate_set_unresolved: bool = False
    # Structured provenance for the evidence the composer actually selected —
    # the guideline row plus every interaction row cited by the phenoconversion
    # engine. Each entry is
    # {kind, row_id, source_class, citation, fields} where `fields` is the
    # structured row content (including the indication branch for a guideline
    # row), so no clinically important value lives only in free-form prose.
    # ADDITIVE: `contributing_edges` keeps its existing shape (a GOLDEN_CASES
    # contract), and `source_class` travels alongside the citation (addendum
    # §4).
    evidence_sources: List[dict] = field(default_factory=list)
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

class ConflictingGuidelineDataError(Exception):
    """
    Raised when two cpic_guideline rows share the same
    (gene, drug, phenotype, indication) lookup key but carry divergent content.

    The lookup key is a 4-tuple, so a duplicate would otherwise be resolved by
    dictionary overwrite (Prompt 5 §2: "No dictionary overwrite"). A later row
    is not more authoritative than an earlier one, and silently dropping a
    branch would change the recommendation, so the affected key is refused
    rather than arbitrarily settled.
    """


# Sourced metabolizer-phenotype vocabulary (star_alleles.csv
# metabolizer_phenotype values plus the sourced indeterminate state).
_PHENOTYPE_BANDS = (
    "poor",
    "intermediate",
    "normal",
    "rapid",
    "ultrarapid",
    "indeterminate",
)


def canonical_phenotype_band(raw: str) -> Optional[str]:
    """
    Extract the canonical phenotype band from a seed phenotype/candidate string.

    Seed `candidate_phenotypes` cells carry the band plus editorial qualifiers
    (e.g. 'intermediate (provisional)', 'indeterminate - no recommendation')
    which `_normalise_candidate_phenotype` does not strip. Returns the sourced
    band term, or None when no band term is present — in which case convergence
    across candidates cannot be established and must not be assumed
    (AGENTS.md Rule #15).
    """
    text = (raw or "").strip().lower()
    for band in _PHENOTYPE_BANDS:
        if text.startswith(band):
            return band
    return None


_REPO_ROOT = Path(__file__).resolve().parents[3]
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "cpic_guidelines.csv"

_CSV_OVERRIDE = os.environ.get("VEDA_CPIC_GUIDELINES_CSV")
if _CSV_OVERRIDE:
    _CSV_PATH = Path(_CSV_OVERRIDE)

_GUIDELINE_CACHE: Optional[Dict[Tuple[str, str, str, str], GuidelineRow]] = None

# The sourced `evidence_level` value that the reference table uses for a row
# whose recommendation is an explicit declination rather than dosing guidance
# (`cpic_guidelines.csv`: CYP2C19/clopidogrel/ultrarapid/non-ACS-non-PCI and
# CYP2C19/clopidogrel/intermediate/neurovascular-stroke-TIA). Such a row MUST
# NOT be reported as a provided recommendation — the structured action field
# would then contradict the sourced row it was selected from.
_NO_RECOMMENDATION_EVIDENCE_LEVEL = "no recommendation"

# (gene_upper, drug_lower, phenotype_lower, indication_lower) keys that appear
# more than once with divergent content. A request that resolves to such a key
# is refused with the conflict-disclosure error instead of silently using
# whichever row happened to be read last.
_CONFLICTED_GUIDELINE_KEYS: set = set()


def _guideline_row_identity(row: GuidelineRow) -> Tuple[str, str, str]:
    """
    Content identity used for duplicate-row detection.

    `source_citation` is deliberately excluded: the same recommendation
    corroborated by a second independent source is corroboration, not a
    conflict.
    """
    return (
        row.recommendation,
        row.evidence_level.strip().lower(),
        row.source_class.strip().lower(),
    )


def _guideline_key(row: GuidelineRow) -> Tuple[str, str, str, str]:
    return (
        row.gene.upper(),
        row.drug_name.lower(),
        row.metabolizer_phenotype.lower(),
        row.indication.lower(),
    )


def _load_guidelines() -> Dict[Tuple[str, str, str, str], GuidelineRow]:
    """
    Load cpic_guidelines.csv keyed by
    (gene_upper, drug_lower, phenotype_lower, indication_lower).

    The indication is part of the lookup key (DATA_MODEL_ADDENDUM.md §3):
    indication-specific CPIC branches are distinct sourced rows and must
    never be merged or defaulted (the earlier single-branch lookup silently
    overwrote the "No recommendation." rows).

    Duplicate keys are resolved explicitly rather than left to dict-overwrite
    (Prompt 5 §2): byte-identical duplicates collapse to one branch and change
    no meaning; content-divergent duplicates are recorded in
    `_CONFLICTED_GUIDELINE_KEYS` and refused at lookup time.
    """
    global _CONFLICTED_GUIDELINE_KEYS
    rows: Dict[Tuple[str, str, str, str], GuidelineRow] = {}
    conflicted: set = set()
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
            key = _guideline_key(row)
            existing = rows.get(key)
            if existing is None:
                rows[key] = row
                continue
            if _guideline_row_identity(existing) != _guideline_row_identity(row):
                conflicted.add(key)
    _CONFLICTED_GUIDELINE_KEYS = conflicted
    return rows


def _get_guidelines() -> Dict[Tuple[str, str, str, str], GuidelineRow]:
    global _GUIDELINE_CACHE
    if _GUIDELINE_CACHE is None:
        _GUIDELINE_CACHE = _load_guidelines()
    return _GUIDELINE_CACHE


def conflicting_guideline_keys() -> set:
    """
    Lookup keys whose reference rows disagree with each other. Exposed for the
    reference-integrity tests; empty for a well-formed reference table.
    """
    _get_guidelines()
    return set(_CONFLICTED_GUIDELINE_KEYS)


def reset_guideline_cache() -> None:
    """Reset the module cache (used by tests to force a fresh CSV load)."""
    global _GUIDELINE_CACHE, _CONFLICTED_GUIDELINE_KEYS
    _GUIDELINE_CACHE = None
    _CONFLICTED_GUIDELINE_KEYS = set()


def get_pair_guideline_rows(gene: str, drug_name: str) -> List[GuidelineRow]:
    """All sourced guideline rows for a (gene, drug) pair, any phenotype/indication."""
    gene_upper = gene.strip().upper()
    drug_lower = drug_name.strip().lower()
    return [
        row
        for row in _get_guidelines().values()
        if row.gene.upper() == gene_upper and row.drug_name.lower() == drug_lower
    ]


def indication_required(gene: str, drug_name: str) -> bool:
    """
    DATA_MODEL_ADDENDUM.md §3: `indication` is REQUIRED for any gene-drug
    pair whose CPIC guideline rows carry indication-specific branches (more
    than one distinct non-empty indication across the pair's rows — e.g.
    CYP2C19 + clopidogrel). Single-indication pairs (e.g. CYP2D6 + codeine,
    all rows 'analgesia') keep the field optional so existing payloads remain
    valid. Never guessed from anything but the sourced rows.
    """
    indications = {
        row.indication.strip() for row in get_pair_guideline_rows(gene, drug_name)
    }
    indications.discard("")
    return len(indications) > 1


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
    indication: Optional[str] = None,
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
    indication : str or None
        Indication branch for the guideline lookup (addendum §3). Required
        upstream (router) for pairs with indication-specific branches; exact
        match only — a non-matching indication yields 'unsupported', never a
        defaulted branch.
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

    # --- Hard block 3: unresolved interaction → never a confident dosing output.
    # The engine identified an interaction it could not resolve, so there is no
    # definite effective phenotype. Composing a guideline row here — or silently
    # falling back to the genetic phenotype — would emit a confident dosing
    # recommendation from an unresolved clinical state (AGENTS.md Rules #2/#15;
    # PRD 'insufficient data' degradation; Prompt 4 safety boundary).
    if pheno.effective_state != EFFECTIVE_STATE_RESOLVED:
        reasoning.extend(pheno.reasoning_path)
        reasoning.append(
            "recommendation composer: hard-blocked — phenoconversion "
            f"effective_state='{pheno.effective_state}'; no definite effective "
            "phenotype exists, so no dosing output may be composed"
        )
        return RecommendationResult(
            genetic_phenotype=genetic_phenotype,
            effective_phenotype=None,
            recommendation=None,
            evidence_level=None,
            recommendation_action="no_recommendation",
            is_ambiguous=False,
            insufficient_data=True,
            ambiguity=None,
            phenoconversion_applied=False,
            contributing_edges=[],
            interaction_warnings=list(pheno.interaction_warnings),
            unsupported=False,
            reasoning_path=reasoning,
        )

    # --- Effective phenotype is the ONLY input to guideline lookup (G2) ---
    effective_phenotype = pheno.effective_phenotype
    reasoning.extend(pheno.reasoning_path)

    indication_key = (indication or "").strip().lower()
    key = (
        gene_upper,
        drug_lower,
        effective_phenotype.strip().lower(),
        indication_key,
    )
    guideline = _get_guidelines().get(key)

    if guideline is None and indication_key == "":
        # Single-indication pairs (e.g. CYP2D6 + codeine, all rows
        # 'analgesia'): the addendum only REQUIRES the field for pairs with
        # indication-specific branches (router enforces the 422 for those).
        # For a single-indication pair the empty indication maps to that one
        # sourced branch — this is a lookup, not a branch choice, so nothing
        # is silently overridden (addendum §3).
        pair_rows = get_pair_guideline_rows(gene_upper, target_drug)
        pair_indications = {row.indication.strip().lower() for row in pair_rows}
        pair_indications.discard("")
        if len(pair_indications) == 1:
            resolved_indication = next(iter(pair_indications))
            key = (
                gene_upper,
                drug_lower,
                effective_phenotype.strip().lower(),
                resolved_indication,
            )
            guideline = _get_guidelines().get(key)
            if guideline is not None:
                reasoning.append(
                    f"cpic_guideline: indication not supplied; pair carries the "
                    f"single sourced indication '{resolved_indication}' — "
                    f"lookup resolved to it (addendum §3)"
                )

    if guideline is None:
        # No sourced guideline row → 'unsupported', never a guessed
        # recommendation (AGENTS.md Rule #1). For pairs with indication-
        # specific branches, an unmatched indication lands here rather than
        # defaulting to another branch (addendum §3).
        reasoning.append(
            f"cpic_guidelines: no row for gene={gene_upper}, drug={target_drug}, "
            f"phenotype={effective_phenotype}"
            + (
                f", indication='{indication_key}'"
                if indication_key
                else ", indication=<none supplied>"
            )
            + " — no recommendation can be "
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

    # --- Cited guideline row found (addendum §4: source_class + the citation
    # --- itself in the trace, so the selected evidence is identifiable) ---
    reasoning.append(
        f"{guideline.reasoning_label} — recommendation selected from "
        f"effective_phenotype='{effective_phenotype}'; "
        f"source: {guideline.source_citation}"
    )

    # --- Duplicate/conflicting reference rows for this exact branch must never
    # --- be silently resolved (Prompt 5 §2: no dictionary overwrite).
    if key in conflicting_guideline_keys():
        raise ConflictingGuidelineDataError(
            f"cpic_guidelines carries divergent rows for gene={gene_upper}, "
            f"drug={target_drug}, phenotype={effective_phenotype}, "
            f"indication='{indication_key}'"
        )

    # --- candidate_set ambiguity (addendum §1): the candidate set is PRESENTED,
    # --- never collapsed to one. Composing a single-band recommendation is only
    # --- legitimate when every candidate converges on the SAME sourced band AND
    # --- that band is the one the recommendation was selected from. Divergent
    # --- (or unverifiable) candidates preserve uncertainty: the candidates
    # --- travel, the dosing text does not (Prompt 5 §4).
    ambiguous_but_resolvable = False
    candidate_set_unresolved = False
    if ambiguity is not None and ambiguity.recommendation_action != "no_recommendation":
        bands = [canonical_phenotype_band(p) for p in ambiguity.candidate_phenotypes]
        selected_band = effective_phenotype.strip().lower()
        converged = (
            bool(bands)
            and all(b is not None for b in bands)
            and len(set(bands)) == 1
        )
        agrees = bool(converged and bands[0] == selected_band)
        if agrees:
            ambiguous_but_resolvable = True
            reasoning.append(
                "recommendation composer: diplotype ambiguity_type="
                f"'{ambiguity.ambiguity_type}' — candidate phenotypes "
                f"{list(ambiguity.candidate_phenotypes)} converge on "
                f"'{bands[0]}' and agree with the selected "
                f"effective_phenotype='{effective_phenotype}'; candidate set "
                "presented for clinical review, never collapsed to a single "
                "confident answer (DATA_MODEL_ADDENDUM.md §1)"
            )
        else:
            candidate_set_unresolved = True
            reasoning.append(
                "recommendation composer: diplotype ambiguity_type="
                f"'{ambiguity.ambiguity_type}' — candidate phenotypes "
                f"{list(ambiguity.candidate_phenotypes)} do NOT converge on a "
                f"single sourced band consistent with the selected "
                f"effective_phenotype='{effective_phenotype}'; uncertainty "
                "preserved, NO dosing output composed "
                "(DATA_MODEL_ADDENDUM.md §1)"
            )

    # --- Structured provenance (addendum §4): the guideline row backing the
    # --- returned recommendation, plus every interaction row the phenoconversion
    # --- step cited, each with its full source citation. `source_class` travels
    # --- alongside. enzyme_interaction_reference has no source_class column in
    # --- the reference data (a documented data gap), so it is reported as null
    # --- rather than guessed.
    evidence_sources: List[dict] = []
    if not candidate_set_unresolved:
        evidence_sources.append(
            {
                "kind": "cpic_guideline",
                "row_id": guideline.row_id,
                "source_class": guideline.source_class,
                "citation": guideline.source_citation,
                "fields": {
                    "gene": guideline.gene,
                    "drug": guideline.drug_name,
                    "phenotype": guideline.metabolizer_phenotype,
                    "indication": guideline.indication,
                    "evidence_level": guideline.evidence_level,
                },
            }
        )
    for edge in [*pheno.contributing_edges, *pheno.disclosure_only_edges]:
        evidence_sources.append(
            {
                "kind": "enzyme_interaction_reference",
                "row_id": edge.row_id,
                "source_class": None,
                "citation": edge.source_citation,
                "fields": {
                    "drug": edge.drug,
                    "enzyme": gene_upper,
                    "interaction_type": edge.interaction_type,
                    "strength": edge.strength,
                },
            }
        )

    # --- Divergent candidate set: present the candidates, compose no dosing.
    if candidate_set_unresolved:
        return RecommendationResult(
            genetic_phenotype=genetic_phenotype,
            effective_phenotype=None,
            recommendation=None,
            evidence_level=None,
            recommendation_action=ambiguity.recommendation_action,
            is_ambiguous=True,
            candidate_set_unresolved=True,
            ambiguity=ambiguity,
            phenoconversion_applied=pheno.phenoconversion_applied,
            contributing_edges=[e.to_dict() for e in pheno.contributing_edges],
            interaction_warnings=list(pheno.interaction_warnings),
            evidence_sources=evidence_sources,
            reasoning_path=reasoning,
        )

    # The sourced row is the authority on whether it is providing dosing
    # guidance. A row classified `No recommendation` declines to recommend
    # (`recommendation` then carries the sourced declination text, which may
    # still contain explicit advice such as "do not default to the ACS/PCI
    # recommendation"). Reporting it as "recommendation_provided" would make
    # the structured action contradict the very row it was selected from, so
    # any consumer gating on the action would treat a declination as dosing
    # guidance. The sourced text and evidence_level continue to travel
    # unchanged, so nothing is hidden — only the structured action is truthful.
    sourced_declination = (
        guideline.evidence_level.strip().lower()
        == _NO_RECOMMENDATION_EVIDENCE_LEVEL
    )
    if sourced_declination:
        action = "no_recommendation"
    elif ambiguous_but_resolvable:
        action = "present_candidates_for_clinical_review"
    else:
        action = "recommendation_provided"

    return RecommendationResult(
        genetic_phenotype=genetic_phenotype,
        effective_phenotype=effective_phenotype,
        recommendation=guideline.recommendation,
        evidence_level=guideline.evidence_level,
        recommendation_action=action,
        is_ambiguous=ambiguous_but_resolvable,
        ambiguity=ambiguity if ambiguous_but_resolvable else None,
        phenoconversion_applied=pheno.phenoconversion_applied,
        contributing_edges=[e.to_dict() for e in pheno.contributing_edges],
        interaction_warnings=list(pheno.interaction_warnings),
        evidence_sources=evidence_sources,
        unsupported=False,
        reasoning_path=reasoning,
    )
