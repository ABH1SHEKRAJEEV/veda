"""
Ancestry Evidence-Coverage Service (Layer 4).

Implements DATA_MODEL_ADDENDUM.md §6 exactly:

  - §6.2: additive, disclosure-only `ancestry_coverage` payload. This service
    NEVER alters phenotype, activity score, recommendation, evidence_level, or
    guideline selection, and never hard-blocks. It is a separate disclosure
    category from `interaction_warnings`.
  - §6.3: `self_reported_ancestry` is validated server-side against the
    canonical input vocabulary. Anything else is rejected (the router maps
    this to the existing `invalid_input` error) — never silently coerced to a
    nearest label. Label matching follows the §6.3 mapping table exactly: no
    new biological-equivalence assumptions (in particular, input `South Asian`
    does NOT match seed label `Central/South Asian`).
  - §6.4: coverage is evaluated per constituent allele of the resolved
    diplotype string: split on '/', strip `xN` copy-number multipliers
    (`*2x2` → `*2`, `*1xN` → `*1`), de-duplicate, order-independent. `*5`
    (whole-gene deletion) is treated as a named allele like any other — it has
    no frequency row, so it yields `no_data` (no frequency is invented).
  - §6.5: aggregation to the weakest evidence — any constituent allele with
    no matching ancestry row → `no_data`; else any matched row with
    `is_data_sparse=true` → `sparse`; else `covered`.

Data source: `supabase/seed-data/ancestry_frequencies.csv` (mirrored 1:1 by
migration 20260910000001 §4). No frequency values are invented or derived;
only row existence and the `is_data_sparse` flag are read. Source class for
all provenance: `ancestry_frequency_literature` (addendum §6.6) — population-
frequency literature is NOT dosing guidance and must never be presented with
the same weight as a CPIC recommendation.
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Sanctioned user-facing wordings (API_SPEC.md "Ancestry evidence-coverage
# statuses"; DATA_MODEL_ADDENDUM.md §6.5). These strings must not be altered.
# ---------------------------------------------------------------------------

SOURCE_CLASS = "ancestry_frequency_literature"

WORDING_COVERED = (
    "Reference allele frequency data for this ancestry group are available "
    "for all alleles in this diplotype."
)
WORDING_SPARSE = (
    "Reference allele frequency data for this diplotype is sparse for the "
    "selected ancestry group. Interpret with caution."
)
WORDING_NO_DATA = (
    "No matching ancestry-frequency reference data are available for this "
    "allele/ancestry combination, so ancestry-based evidence coverage cannot "
    "be assessed for this result."
)

# ---------------------------------------------------------------------------
# §6.3 canonical input vocabulary and label matching
# ---------------------------------------------------------------------------

# Canonical application-level input labels (DATA_MODEL_ADDENDUM.md §6.3).
# These are a convenience/UI vocabulary only — they do NOT assert that any
# populations are biologically identical.
CANONICAL_ANCESTRY_INPUTS: FrozenSet[str] = frozenset(
    {
        "European",
        "Ashkenazi Jewish",
        "East Asian",
        "Sub-Saharan African",
        "African",
        "South Asian",
        "Southeast Asian",
        "East/Southeast Asian",
        "Native Oceanian",
        "Near Eastern",
    }
)

# §6.3 mapping table: input label → seed label(s) whose rows may be matched.
# Defaults to exact seed-label match; the two documented exceptions are:
#   - `South Asian` matches ONLY the `South Asian` seed label. Where a gene
#     only carries `Central/South Asian` rows, the result is `no_data` for
#     this input label — NOT a mapped match (no repo source states the two
#     labels denote the same population).
#   - `Southeast Asian` matches the source-defined aggregate label
#     `East/Southeast Asian` — a label-containment reading of the same source
#     label, not a biological claim.
_SEED_LABEL_MATCHES: Dict[str, FrozenSet[str]] = {
    "European": frozenset({"European"}),
    "Ashkenazi Jewish": frozenset({"Ashkenazi Jewish"}),
    "East Asian": frozenset({"East Asian"}),
    "Sub-Saharan African": frozenset({"Sub-Saharan African"}),
    "African": frozenset({"African"}),
    "South Asian": frozenset({"South Asian"}),
    "Southeast Asian": frozenset({"East/Southeast Asian"}),
    "East/Southeast Asian": frozenset({"East/Southeast Asian"}),
    "Native Oceanian": frozenset({"Native Oceanian"}),
    "Near Eastern": frozenset({"Near Eastern"}),
}


class AncestryInputError(ValueError):
    """
    Raised when `self_reported_ancestry` is not in the §6.3 canonical input
    vocabulary (engineering rule 8: validate all external inputs; never
    silently coerce to a nearest label). The router maps this to the existing
    `invalid_input` error response.
    """


def validate_ancestry_input(raw: Optional[str]) -> str:
    """
    Validate `self_reported_ancestry` against the §6.3 canonical vocabulary.

    Exact string match only (case-sensitive, after whitespace strip) — no
    fuzzy matching, no case coercion, no nearest-label guessing.

    Returns the stripped canonical label.

    Raises AncestryInputError for anything outside the vocabulary.
    """
    if raw is None:
        raise AncestryInputError("self_reported_ancestry is required")
    label = raw.strip()
    if label not in CANONICAL_ANCESTRY_INPUTS:
        raise AncestryInputError(f"unsupported ancestry label: {label!r}")
    return label


# ---------------------------------------------------------------------------
# §6.4 diplotype → allele decomposition
# ---------------------------------------------------------------------------

# Strip a copy-number multiplier: `*2x2` → `*2`; `*1xN` → `*1`; `*41x3` → `*41`.
# The duplication count itself has no frequency semantics (§6.4) and is not
# looked up. Plain alleles (`*4`) are unaffected.
_MULTIPLIER_RE = re.compile(r"^(?P<base>.+?)x(?:\d+|N)$", re.IGNORECASE)


def decompose_diplotype(diplotype_str: str) -> List[str]:
    """
    Decompose a diplotype string into its constituent alleles (§6.4).

    - split on '/' (ordinary diplotypes: `*1/*4`)
    - strip `xN` multipliers (`*2x2` → `*2`, `*1xN` → `*1`)
    - de-duplicate while preserving first-seen order (order is irrelevant to
      the coverage lookup; `*1/*1xN` → [`*1`])

    `*5` (whole-gene deletion) is kept as a named allele like any other — the
    seed data has no frequency row for it, so it yields `no_data` downstream
    (no frequency is invented).
    """
    alleles: List[str] = []
    for part in diplotype_str.split("/"):
        part = part.strip()
        if not part:
            continue
        m = _MULTIPLIER_RE.match(part)
        base = m.group("base") if m else part
        if base not in alleles:
            alleles.append(base)
    return alleles


# ---------------------------------------------------------------------------
# Seed data loading (same conventions as the other reference services)
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "ancestry_frequencies.csv"

_CSV_OVERRIDE = os.environ.get("VEDA_ANCESTRY_FREQUENCIES_CSV")
if _CSV_OVERRIDE:
    _CSV_PATH = Path(_CSV_OVERRIDE)


@dataclass(frozen=True)
class AncestryFrequencyRow:
    """One ancestry_frequencies.csv seed row (mirrored 1:1 by migration §4)."""

    gene: str
    allele: str
    ancestry_group: str
    frequency_percent: str  # verbatim string range — never parsed/re-derived
    is_data_sparse: bool
    source_citation: str
    row_id: str = ""


@dataclass
class AncestryCoverageResult:
    """
    Disclosure-only coverage result (§6.2 shape).

    `detail` carries the sanctioned §6.5 wording for the computed status.
    `reasoning_entries` are appended to the /recommend reasoning_path by the
    router; every entry cites `source_class=ancestry_frequency_literature`.
    """

    self_reported_ancestry: str
    status: str  # 'covered' | 'sparse' | 'no_data'
    detail: List[str] = field(default_factory=list)
    reasoning_entries: List[str] = field(default_factory=list)
    matched_row_ids: List[str] = field(default_factory=list)
    unresolved_alleles: List[str] = field(default_factory=list)


# Index: (gene_upper, allele) → rows. Multiple ancestry groups per allele.
_FREQUENCY_INDEX: Optional[Dict[Tuple[str, str], List[AncestryFrequencyRow]]] = None


def _load_frequency_index() -> Dict[Tuple[str, str], List[AncestryFrequencyRow]]:
    """Load ancestry_frequencies.csv indexed by (gene_upper, allele)."""
    index: Dict[Tuple[str, str], List[AncestryFrequencyRow]] = {}
    with open(_CSV_PATH, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for i, r in enumerate(reader):
            row = AncestryFrequencyRow(
                gene=r["gene"].strip(),
                allele=r["allele"].strip(),
                ancestry_group=r["ancestry_group"].strip(),
                frequency_percent=r["frequency_percent"].strip(),
                is_data_sparse=r["is_data_sparse"].strip().lower() == "true",
                source_citation=r["source_citation"].strip(),
                row_id=str(i + 1),  # 1-based CSV row id (migration §4 mirror)
            )
            index.setdefault((row.gene.upper(), row.allele), []).append(row)
    return index


def _get_frequency_index() -> Dict[Tuple[str, str], List[AncestryFrequencyRow]]:
    global _FREQUENCY_INDEX
    if _FREQUENCY_INDEX is None:
        _FREQUENCY_INDEX = _load_frequency_index()
    return _FREQUENCY_INDEX


def reset_ancestry_cache() -> None:
    """Reset the module cache (used by tests to force a fresh CSV load)."""
    global _FREQUENCY_INDEX
    _FREQUENCY_INDEX = None


# ---------------------------------------------------------------------------
# §6.5 coverage evaluation (aggregation to the weakest evidence)
# ---------------------------------------------------------------------------

_WORDINGS = {
    "covered": WORDING_COVERED,
    "sparse": WORDING_SPARSE,
    "no_data": WORDING_NO_DATA,
}


def evaluate_ancestry_coverage(
    gene: str,
    diplotype_str: str,
    ancestry_input: str,
) -> AncestryCoverageResult:
    """
    Compute the ancestry evidence-coverage disclosure for a resolved diplotype.

    Purely additive and disclosure-only: reads seed-row existence and
    `is_data_sparse` only — no frequency values are returned, derived, or
    invented, and nothing here feeds back into any clinical computation.

    Parameters
    ----------
    gene : str
        Gene symbol of the resolved diplotype.
    diplotype_str : str
        The resolved diplotype string from the star-allele reference (§6.4:
        decomposition uses the alleles literally present in that string).
    ancestry_input : str
        The canonical, already-validated `self_reported_ancestry` label.
    """
    gene_upper = gene.strip().upper()
    label = validate_ancestry_input(ancestry_input)  # defensive re-validation
    seed_labels = _SEED_LABEL_MATCHES[label]
    index = _get_frequency_index()

    matched_rows: List[AncestryFrequencyRow] = []
    unresolved: List[str] = []

    for allele in decompose_diplotype(diplotype_str):
        rows = [
            row
            for row in index.get((gene_upper, allele), [])
            if row.ancestry_group in seed_labels
        ]
        if rows:
            matched_rows.extend(rows)
        else:
            unresolved.append(allele)

    # §6.5 aggregation — minimum safe rule: partial allele coverage must not
    # be presented as full coverage.
    if unresolved:
        status = "no_data"
    elif any(row.is_data_sparse for row in matched_rows):
        status = "sparse"
    else:
        status = "covered"

    # --- Provenance (engineering rule 3; addendum §6.2/§6.6) ---
    # One entry per matched seed row; one entry per allele with no matching
    # row (the absence is itself the sourced fact — no row id is fabricated).
    reasoning: List[str] = []
    for row in matched_rows:
        # The row id alone is not auditable: a reader of the trace must be able
        # to see WHICH allele and WHICH ancestry group the cited row describes
        # without opening the CSV (engineering rule 3). Every value below is read
        # from the row itself. The stable row id stays first as the citation
        # anchor.
        #
        # Both `frequency_percent` AND `source_citation` are deliberately
        # EXCLUDED. The seed citations embed the published frequency in their
        # own text (e.g. "reports 18% average in European subjects; ... CSV
        # frequency_percent: 18-22"), so reproducing them here would place a
        # population frequency directly beside an individual's genotype — the
        # exact genotype-from-population-frequency inference §6.3 forbids and
        # the "no frequency values are returned" contract this service holds.
        # The row id + table name + source_class still identify the sourced row
        # unambiguously; the citation text lives in the reference table.
        reasoning.append(
            f"ancestry flag: ancestry_allele_frequency row id: {row.row_id} "
            f"(gene={row.gene}, allele={row.allele}, "
            f"ancestry_group={row.ancestry_group}, "
            f"is_data_sparse={str(row.is_data_sparse).lower()}) — "
            f"{status} (source_class={SOURCE_CLASS})"
        )
    for allele in unresolved:
        reasoning.append(
            f"ancestry flag: no ancestry_allele_frequency row for "
            f"gene={gene_upper}, allele={allele}, ancestry_group="
            f"{label} (source_class={SOURCE_CLASS}) — evidence coverage "
            f"cannot be assessed; no frequency invented"
        )

    return AncestryCoverageResult(
        self_reported_ancestry=label,
        status=status,
        detail=[_WORDINGS[status]],
        reasoning_entries=reasoning,
        matched_row_ids=[row.row_id for row in matched_rows],
        unresolved_alleles=unresolved,
    )
