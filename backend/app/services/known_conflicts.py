"""
Known-conflicts reference service.

Implements evidence-conflict detection as a deterministic lookup table with a
hard-block rule. This is NOT a machine-learning model, embedding search, or
literature retrieval pipeline — it is a plain CSV-backed dict lookup that
matches (gene_upper, entity_lower) keys against rows in known_conflicts.csv.

Architecture contract (docs/ENGINEERING_RULES.md + API_SPEC.md):
  - Any query whose (gene, entity) pair appears in this table with
    status='unresolved' MUST return 409 conflicting_source_data.
  - No phenotype, no activity score, and no recommendation is computed.
  - Both conflicting source positions are returned side-by-side so the caller
    can see the disagreement explicitly.
  - Future conflicts are added as data rows in known_conflicts.csv and the
    migration; no code change is required.
  - This check extends the existing G12 terbinafine hard-block pattern so that
    terbinafine (and every future conflict) is caught here rather than by a
    single hardcoded BLOCKED-CONFLICTING strength value in enzyme_interactions.csv.

Lookup keys:
  - Drug entity:     (gene_upper, drug_name_lower)  — matched against active_medications
  - Diplotype entity: (gene_upper, diplotype_str)   — matched against genotype_input
    (both canonical form and allele-order swap, consistent with diplotype_caller)
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KnownConflictRow:
    """One row from known_conflicts.csv."""

    gene: str
    entity: str
    conflict_description: str
    source_a: str
    source_a_position: str
    source_b: str
    source_b_position: str
    status: str  # 'unresolved' | 'resolved'
    date_flagged: str
    row_id: str = ""

    @property
    def is_active(self) -> bool:
        """Only unresolved conflicts trigger the hard-block."""
        return self.status.strip().lower() == "unresolved"


# ---------------------------------------------------------------------------
# CSV seed path
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _get_csv_path() -> Path:
    override = os.environ.get("VEDA_KNOWN_CONFLICTS_CSV")
    if override:
        return Path(override)
    return _REPO_ROOT / "supabase" / "seed-data" / "known_conflicts.csv"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

# Module-level cache.
_CACHE: Optional[List[KnownConflictRow]] = None


def _load_csv() -> List[KnownConflictRow]:
    rows: List[KnownConflictRow] = []
    csv_path = _get_csv_path()
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for i, r in enumerate(reader):
            rows.append(
                KnownConflictRow(
                    gene=r["gene"].strip(),
                    entity=r["entity"].strip(),
                    conflict_description=r["conflict_description"].strip(),
                    source_a=r["source_a"].strip(),
                    source_a_position=r["source_a_position"].strip(),
                    source_b=r["source_b"].strip(),
                    source_b_position=r["source_b_position"].strip(),
                    status=r["status"].strip(),
                    date_flagged=r["date_flagged"].strip(),
                    row_id=str(i + 1),
                )
            )
    return rows


def _get_rows(db_rows: Optional[List[dict]] = None) -> List[KnownConflictRow]:
    """Return the known-conflicts list (CSV cache or injected DB rows)."""
    global _CACHE
    if db_rows is not None:
        return [
            KnownConflictRow(
                gene=r["gene"],
                entity=r["entity"],
                conflict_description=r["conflict_description"],
                source_a=r["source_a"],
                source_a_position=r["source_a_position"],
                source_b=r["source_b"],
                source_b_position=r["source_b_position"],
                status=r["status"],
                date_flagged=str(r.get("date_flagged", "")),
                row_id=str(r.get("id", "")),
            )
            for r in db_rows
        ]
    if _CACHE is None:
        _CACHE = _load_csv()
    return _CACHE


def reset_cache() -> None:
    """Reset module cache (used by tests)."""
    global _CACHE
    _CACHE = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def check_medication_conflict(
    gene: str,
    medication: str,
    db_rows: Optional[List[dict]] = None,
) -> Optional[KnownConflictRow]:
    """
    Return the active conflict row for (gene, medication) if one exists,
    else None.

    Called per active medication before phenoconversion begins.
    """
    gene_upper = gene.strip().upper()
    med_lower = medication.strip().lower()
    for row in _get_rows(db_rows):
        if row.is_active and row.gene.upper() == gene_upper and row.entity.lower() == med_lower:
            return row
    return None


def check_diplotype_conflict(
    gene: str,
    genotype_input: str,
    db_rows: Optional[List[dict]] = None,
) -> Optional[KnownConflictRow]:
    """
    Return the active conflict row for (gene, diplotype) if one exists.

    Checks both allele orderings (consistent with diplotype_caller normalisation)
    so '*17/*2' and '*2/*17' both match the seeded '*2/*17' entity.
    """
    gene_upper = gene.strip().upper()
    raw = genotype_input.strip()

    candidates = [raw]
    if "/" in raw:
        parts = raw.split("/", 1)
        a, b = parts[0].strip(), parts[1].strip()
        if a != b:
            candidates.append(f"{b}/{a}")

    for row in _get_rows(db_rows):
        if row.is_active and row.gene.upper() == gene_upper:
            entity = row.entity.strip()
            for c in candidates:
                if c == entity:
                    return row
    return None


def get_all_active_conflicts(
    db_rows: Optional[List[dict]] = None,
) -> List[KnownConflictRow]:
    """Return all rows with status='unresolved'. Used by tests."""
    return [r for r in _get_rows(db_rows) if r.is_active]
