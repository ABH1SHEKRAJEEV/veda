"""
Diplotype Caller service.

Deterministic rule-based lookup against the star_allele_reference seed data.
The service is loaded in one of two modes:

  1. Database mode (production): queries the Supabase star_allele_reference
     table via the db client injected at startup.
  2. Offline/test mode: reads directly from the CSV seed file. This lets tests
     run without a live Supabase connection, against the exact same source data
     that the migration inserts.

Behavioural contract (from ARCHITECTURE.md + docs/ENGINEERING_RULES.md):
  - Never guesses on phase ambiguity → returns is_ambiguous=True + structured
    ambiguity object (ambiguity_type, candidate_diplotypes,
    candidate_phenotypes, recommendation_action) — never prose (addendum §1).
  - Numeric activity scores end-to-end for CYP2D6 (addendum §2): allele
    activity value per CPIC table → sum → diplotype activity score → genetic
    phenotype via band lookup. This module reads the pre-computed score from
    the seed row; band lookup lives in phenoconversion_engine.score_to_band().
  - Always returns a non-empty reasoning_path citing the specific seed row.
  - Never returns a fabricated phenotype for an unsupported gene/diplotype.
  - Maintains genetic_phenotype as a distinct field (engineering rule 4).
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Structured ambiguity object (DATA_MODEL_ADDENDUM.md §1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AmbiguityInfo:
    """
    Structured replacement for prose-based ambiguous_alternatives.

    - ambiguity_type: 'indeterminate' → composer MUST hard-block with
      recommendation_action='no_recommendation'. 'candidate_set' → present all
      candidates, never collapse to one.
    - candidate_diplotypes / candidate_phenotypes: parallel candidate lists.
    - recommendation_action: 'no_recommendation' |
      'present_candidates_for_clinical_review'.
    """

    ambiguity_type: str  # "indeterminate" | "candidate_set"
    candidate_diplotypes: List[str] = field(default_factory=list)
    candidate_phenotypes: List[str] = field(default_factory=list)
    recommendation_action: str = "no_recommendation"


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StarAlleleRow:
    """In-memory representation of one star_allele_reference row."""

    gene: str
    diplotype: str
    metabolizer_phenotype: str
    is_ambiguous: bool
    # Structured ambiguity fields (addendum §1); empty when not ambiguous.
    candidate_diplotypes: List[str] = field(default_factory=list)
    candidate_phenotypes: List[str] = field(default_factory=list)
    # Numeric activity score (addendum §2). None when the seed row carries no
    # score (e.g. CYP2C19/CYP2C9 rows, or CYP2D6 ultrarapid '>2.25').
    activity_score: Optional[float] = None
    activity_score_is_range: bool = False  # True for '>2.25'-style seed values
    source_citation: str = ""
    # row_id is set when loaded from DB; stays empty in CSV mode
    row_id: str = ""

    @property
    def reasoning_label(self) -> str:
        if self.row_id:
            return f"star_allele_reference row id: {self.row_id}"
        return (
            f"star_allele_reference seed data: "
            f"gene={self.gene}, diplotype={self.diplotype}, "
            f"source={self.source_citation}"
        )


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class DiplotypeResult:
    found: bool = False
    gene: str = ""
    diplotype: str = ""
    genetic_phenotype: str = ""
    confidence: str = ""
    is_ambiguous: bool = False
    # Legacy prose alternatives — kept for backwards compatibility with the
    # /diplotype endpoint contract (API_SPEC.md) and existing tests. The
    # structured object below is authoritative for new code paths.
    ambiguous_alternatives: List[str] = field(default_factory=list)
    ambiguity: Optional[AmbiguityInfo] = None
    # Numeric activity score from the seed row (None when absent).
    activity_score: Optional[float] = None
    activity_score_is_range: bool = False
    reasoning_path: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# CSV seed file path (relative to this module, then up to the repo root)
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]  # backend/app/services/ -> repo root
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "star_alleles.csv"

# Fallback: allow override via environment variable (for test environments)
_CSV_OVERRIDE = os.environ.get("VEDA_STAR_ALLELES_CSV")
if _CSV_OVERRIDE:
    _CSV_PATH = Path(_CSV_OVERRIDE)


def _parse_activity_score(raw: str) -> Tuple[Optional[float], bool]:
    """
    Parse the activity_score field from the CSV.

    Numeric values ('2.0', '0') → (float, False).
    Range-style values ('>2.25') → (None, True) — the score is above the
    threshold but has no single numeric value; phenoconversion arithmetic is
    not applied to range scores.
    Empty → (None, False).
    """
    raw = raw.strip()
    if not raw:
        return None, False
    if raw.startswith(">") or raw.startswith("<"):
        return None, True
    try:
        return float(raw), False
    except ValueError:
        # Unparseable → treat as absent rather than guessing (engineering rule 15)
        return None, False


def _parse_list(raw: str) -> List[str]:
    """Parse a CSV cell holding one candidate per row (or empty)."""
    raw = raw.strip()
    if not raw:
        return []
    return [raw]


def _normalise_candidate_phenotype(raw: str) -> str:
    """
    Seed candidate_phenotypes cells may carry a trailing editorial note
    (e.g. 'indeterminate - no recommendation'). Keep the phenotype term only,
    so the structured ambiguity object exposes 'indeterminate' — the note
    itself is enforced by recommendation_action, not duplicated in the term.
    """
    return raw.split(" - ", 1)[0].strip()


def _ambiguity_from_row(row: "StarAlleleRow") -> AmbiguityInfo:
    """
    Build the structured ambiguity object for an ambiguous seed row.

    Per addendum §1: 'indeterminate' rows MUST map to
    recommendation_action='no_recommendation'. Seed rows carry the candidate
    set explicitly (candidate_diplotypes / candidate_phenotypes columns).
    """
    phenotype = row.metabolizer_phenotype
    # The *1/*22 seed row marks this explicitly ("indeterminate - no
    # recommendation"); never present a guessed standard phenotype alongside it.
    is_indeterminate = phenotype.startswith("indeterminate")
    return AmbiguityInfo(
        ambiguity_type="indeterminate" if is_indeterminate else "candidate_set",
        candidate_diplotypes=list(row.candidate_diplotypes),
        candidate_phenotypes=[
            _normalise_candidate_phenotype(p) for p in row.candidate_phenotypes
        ],
        recommendation_action=(
            "no_recommendation" if is_indeterminate else "present_candidates_for_clinical_review"
        ),
    )


def _load_csv_reference() -> Dict[Tuple[str, str], StarAlleleRow]:
    """
    Load the star_alleles.csv seed file into a lookup dict keyed by
    (gene_upper, diplotype). Raises FileNotFoundError if not found.
    """
    rows: Dict[Tuple[str, str], StarAlleleRow] = {}

    with open(_CSV_PATH, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for csv_row in reader:
            gene = csv_row["gene"].strip()
            diplotype = csv_row["diplotype"].strip()
            phenotype = csv_row["metabolizer_phenotype"].strip()
            is_amb_raw = csv_row.get("is_ambiguous", "false").strip().lower()
            is_ambiguous = is_amb_raw == "true"
            score, score_is_range = _parse_activity_score(
                csv_row.get("activity_score", "")
            )
            candidate_diplotypes = _parse_list(csv_row.get("candidate_diplotypes", ""))
            candidate_phenotypes = _parse_list(
                csv_row.get("candidate_phenotypes", "")
            )
            citation = csv_row["source_citation"].strip()

            row = StarAlleleRow(
                gene=gene,
                diplotype=diplotype,
                metabolizer_phenotype=phenotype,
                is_ambiguous=is_ambiguous,
                candidate_diplotypes=candidate_diplotypes,
                candidate_phenotypes=candidate_phenotypes,
                activity_score=score,
                activity_score_is_range=score_is_range,
                source_citation=citation,
            )
            key = (gene.upper(), diplotype)
            rows[key] = row

    return rows


# Module-level cache: loaded once per process.
_REFERENCE_CACHE: Optional[Dict[Tuple[str, str], StarAlleleRow]] = None


def _get_reference(
    db_rows: Optional[List[dict]] = None,
) -> Dict[Tuple[str, str], StarAlleleRow]:
    """
    Return the star allele reference dictionary.

    If db_rows is supplied (list of dicts from Supabase query), they take
    priority. Otherwise falls back to the CSV cache.
    """
    global _REFERENCE_CACHE

    if db_rows is not None:
        result: Dict[Tuple[str, str], StarAlleleRow] = {}
        for r in db_rows:
            gene = r["gene"]
            diplotype = r["diplotype"]
            alts_raw = r.get("candidate_diplotypes") or r.get("ambiguous_alternatives") or []
            cands_pheno = r.get("candidate_phenotypes") or []
            if isinstance(alts_raw, str):
                alts_raw = [alts_raw] if alts_raw else []
            if isinstance(cands_pheno, str):
                cands_pheno = [cands_pheno] if cands_pheno else []
            score_raw = r.get("activity_score")
            if isinstance(score_raw, str):
                score, score_is_range = _parse_activity_score(score_raw)
            else:
                score = None if score_raw is None else float(score_raw)
                score_is_range = False
            row = StarAlleleRow(
                gene=gene,
                diplotype=diplotype,
                metabolizer_phenotype=r["metabolizer_phenotype"],
                is_ambiguous=bool(r.get("is_ambiguous", False)),
                candidate_diplotypes=list(alts_raw),
                candidate_phenotypes=list(cands_pheno),
                activity_score=score,
                activity_score_is_range=score_is_range,
                source_citation=r.get("source_citation", ""),
                row_id=str(r.get("id", "")),
            )
            result[(gene.upper(), diplotype)] = row
        return result

    if _REFERENCE_CACHE is None:
        _REFERENCE_CACHE = _load_csv_reference()
    return _REFERENCE_CACHE


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------


def _normalise_diplotype(raw: str) -> List[str]:
    """
    Return candidate diplotype strings to look up for a given raw input.

    For a diplotype like '*1/*4' this returns:
      ['*1/*4', '*4/*1']
    so that allele-order differences are handled without guessing phase.

    For inputs that already appear in the reference as-is (e.g. '*1/*1xN')
    no reordering is attempted beyond the standard swap.
    """
    raw = raw.strip()
    if "/" not in raw:
        return [raw]
    parts = raw.split("/", 1)
    a, b = parts[0].strip(), parts[1].strip()
    candidates = [f"{a}/{b}"]
    if a != b:
        candidates.append(f"{b}/{a}")
    return candidates


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def known_genes() -> List[str]:
    """Whitelist of gene symbols present in the star-allele reference table.

    Used for server-side input validation (engineering rule 8): gene names are
    validated against the reference tables, not accepted as arbitrary strings.
    """
    return sorted({g for g, _ in _get_reference().keys()})


def call_diplotype(
    gene: str,
    genotype_input: str,
    db_rows: Optional[List[dict]] = None,
) -> DiplotypeResult:
    """
    Resolve genotype_input for the given gene to a metabolizer phenotype.

    Returns
    -------
    DiplotypeResult
        .found=False  → gene/diplotype not in reference → 'unsupported'
        .is_ambiguous=True → structured .ambiguity object + legacy prose list
        .found=True + .is_ambiguous=False → high-confidence result with a
        numeric activity score when the seed row provides one.
    """
    reference = _get_reference(db_rows)
    gene_upper = gene.strip().upper()
    candidates = _normalise_diplotype(genotype_input)

    matched_row: Optional[StarAlleleRow] = None
    matched_diplotype: str = ""

    for candidate in candidates:
        key = (gene_upper, candidate)
        if key in reference:
            matched_row = reference[key]
            matched_diplotype = candidate
            break

    # --- Gene entirely unknown ---
    gene_known = any(g == gene_upper for g, _ in reference)
    if not gene_known:
        return DiplotypeResult(found=False, gene=gene, diplotype=genotype_input)

    # --- Diplotype not in reference for known gene ---
    if matched_row is None:
        return DiplotypeResult(found=False, gene=gene, diplotype=genotype_input)

    # --- Ambiguous row in reference → structured ambiguity object ---
    if matched_row.is_ambiguous:
        ambiguity = _ambiguity_from_row(matched_row)
        # Legacy prose list: keep the candidate diplotypes visible to existing
        # /diplotype consumers, but the structured object is authoritative.
        legacy_alternatives = list(matched_row.candidate_diplotypes) or [
            matched_diplotype
        ]
        return DiplotypeResult(
            found=True,
            gene=gene,
            diplotype=matched_diplotype,
            genetic_phenotype=matched_row.metabolizer_phenotype,
            confidence="ambiguous",
            is_ambiguous=True,
            ambiguous_alternatives=legacy_alternatives,
            ambiguity=ambiguity,
            activity_score=matched_row.activity_score,
            activity_score_is_range=matched_row.activity_score_is_range,
            reasoning_path=[matched_row.reasoning_label],
        )

    # --- Unambiguous hit ---
    return DiplotypeResult(
        found=True,
        gene=gene,
        diplotype=matched_diplotype,
        genetic_phenotype=matched_row.metabolizer_phenotype,
        confidence="high",
        is_ambiguous=False,
        ambiguous_alternatives=[],
        ambiguity=None,
        activity_score=matched_row.activity_score,
        activity_score_is_range=matched_row.activity_score_is_range,
        reasoning_path=[matched_row.reasoning_label],
    )
