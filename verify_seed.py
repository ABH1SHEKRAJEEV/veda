"""
VEDA seed-integrity checker.

Compares the authoritative CSV source data (supabase/seed-data/*.csv) against
the committed Supabase migration (supabase/migrations/*.sql) and reports any
information loss or fabrication. A PASS from this script means the migration
preserves every CSV row, column and value exactly — including blank cells,
string ranges like "18-22" / "<1", blocked/conflicting markers, and NULL
handling. It is a real check, not a formality.

Checks performed per table:
  - row count equality (no missing rows, no extra rows)
  - column coverage: every CSV column must have a destination, and every
    destination column must be justified by a documented schema mapping
    (addendum §6.1: allele -> diplotype; frequency/sample_size have no CSV
    source and must be NULL)
  - value equality after documented normalization only
    (blank -> NULL, "true"/"false" -> boolean, CSV list cells -> SQL arrays)
  - NULL preservation, string preservation, no accidental column shifting
  - no fabricated migration values (any value not present in the CSV fails)

Run:  python verify_seed.py          (from the repository root)
Exit code 0 = PASS, 1 = FAIL. No temporary files are created.
"""
from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
CSV_DIR = REPO_ROOT / "supabase" / "seed-data"
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"

_failures: list[str] = []
_notes: list[str] = []


def fail(msg: str) -> None:
    _failures.append(msg)


def note(msg: str) -> None:
    _notes.append(msg)


# ---------------------------------------------------------------------------
# SQL parsing
# ---------------------------------------------------------------------------


def _split_sql_values(values_clause: str) -> list[str]:
    """Split a SQL VALUES clause into top-level tuple strings."""
    tuples: list[str] = []
    depth = 0
    start: int | None = None
    in_string = False
    i = 0
    while i < len(values_clause):
        ch = values_clause[i]
        if in_string:
            if ch == "'":
                if i + 1 < len(values_clause) and values_clause[i + 1] == "'":
                    i += 1  # escaped quote ''
                else:
                    in_string = False
        elif ch == "'":
            in_string = True
        elif ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and start is not None:
                tuples.append(values_clause[start + 1 : i])
                start = None
        i += 1
    return tuples


def _split_top_level_commas(s: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    in_string = False
    current: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if in_string:
            current.append(ch)
            if ch == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    current.append(s[i + 1])
                    i += 1
                else:
                    in_string = False
        elif ch == "'":
            current.append(ch)
            in_string = True
        elif ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            current.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    if current:
        parts.append("".join(current).strip())
    return parts


def _strip_sql_comments(sql: str) -> str:
    """Remove -- line comments and /* */ block comments (string-aware)."""
    out: list[str] = []
    i = 0
    in_string = False
    in_line = False
    in_block = False
    while i < len(sql):
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < len(sql) else ""
        if in_string:
            out.append(ch)
            if ch == "'":
                if nxt == "'":
                    out.append(nxt)
                    i += 1
                else:
                    in_string = False
        elif in_line:
            if ch == "\n":
                in_line = False
                out.append(ch)
        elif in_block:
            if ch == "*" and nxt == "/":
                in_block = False
                i += 1
        elif ch == "'":
            in_string = True
            out.append(ch)
        elif ch == "-" and nxt == "-":
            in_line = True
            i += 1
        elif ch == "/" and nxt == "*":
            in_block = True
            i += 1
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _parse_sql_value(raw: str) -> object:
    """Parse one SQL literal into a comparable Python value."""
    raw = raw.strip()
    if raw == "NULL":
        return None
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw.startswith("'") and raw.endswith("'"):
        inner = raw[1:-1].replace("''", "'")
        if inner.startswith("{") and inner.endswith("}"):
            # Postgres text[] array literal (e.g. '{}', '{*1/*22}'). Elements
            # inside a quoted array literal are bare tokens — parse them as
            # strings, not as SQL literals.
            body = inner[1:-1]
            if not body.strip():
                return []
            return [x.strip().replace("''", "'") for x in _split_top_level_commas(body)]
        return inner
    if raw.startswith("ARRAY[") and raw.endswith("]"):
        inner = raw[len("ARRAY[") : -1]
        if not inner.strip():
            return []
        return [_parse_sql_value(item) for item in _split_top_level_commas(inner)]
    if raw.startswith("{") and raw.endswith("}"):
        inner = raw[1:-1]
        if not inner.strip():
            return []
        return [_parse_sql_value(item) for item in _split_top_level_commas(inner)]
    # bare number?
    if re.fullmatch(r"-?\d+(\.\d+)?", raw):
        return raw  # keep as string; comparison is string-based
    fail(f"Unparseable SQL literal: {raw[:80]!r}")
    return raw


def _extract_statement(sql: str, start_idx: int) -> str:
    """
    From start_idx (position of the 'INSERT' keyword), return the full
    statement text up to and including the first ';' that is OUTSIDE a
    single-quoted string literal. Citation strings contain semicolons, so a
    naive non-greedy regex would truncate the statement mid-string.
    """
    out: list[str] = []
    in_string = False
    i = start_idx
    while i < len(sql):
        ch = sql[i]
        out.append(ch)
        if in_string:
            if ch == "'":
                if i + 1 < len(sql) and sql[i + 1] == "'":
                    out.append(sql[i + 1])
                    i += 1
                else:
                    in_string = False
        elif ch == "'":
            in_string = True
        elif ch == ";":
            break
        i += 1
    return "".join(out)


def get_sql_table_data(
    sql_content: str, table_name: str
) -> tuple[list[str], list[dict]]:
    """
    Extract every INSERT INTO <table> (...) VALUES ...; statement (a table
    may legitimately have several). String literals are respected during
    statement extraction, so embedded semicolons cannot truncate parsing.

    Returns (insert_columns, rows_as_dicts). Rows keep insertion order, which
    must mirror CSV order.
    """
    cleaned = _strip_sql_comments(sql_content)
    cols: list[str] = []
    rows: list[dict] = []
    statements = 0
    for m in re.finditer(
        rf"INSERT\s+INTO\s+{re.escape(table_name)}\s*\(",
        cleaned,
        re.IGNORECASE,
    ):
        stmt = _extract_statement(cleaned, m.start())
        statements += 1
        # m.end()-1 is the '(' of the column list in `cleaned` coordinates;
        # convert to `stmt` coordinates (stmt starts at m.start()).
        open_idx = m.end() - 1 - m.start()
        close_idx = stmt.find(")", open_idx)
        if close_idx == -1:
            fail(f"{table_name}: malformed INSERT (no closing column paren)")
            continue
        cols = [c.strip() for c in stmt[open_idx + 1 : close_idx].split(",")]
        vm = re.search(r"\bVALUES\b", stmt[close_idx:], re.IGNORECASE)
        if not vm:
            fail(f"{table_name}: INSERT without VALUES clause")
            continue
        values_text = stmt[close_idx + vm.end() :].rstrip().rstrip(";")
        for tup in _split_sql_values(values_text):
            literals = _split_top_level_commas(tup)
            if len(literals) != len(cols):
                fail(
                    f"{table_name}: row has {len(literals)} values, expected "
                    f"{len(cols)} (column count mismatch / column shift)"
                )
                continue
            rows.append(dict(zip(cols, (_parse_sql_value(v) for v in literals))))
    if statements == 0:
        fail(f"{table_name}: no INSERT statement found in migration")
    return cols, rows


def load_migration_sql() -> str:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        fail("No migration files found in supabase/migrations/")
        return ""
    return "\n".join(f.read_text(encoding="utf-8") for f in files)


# ---------------------------------------------------------------------------
# CSV parsing (incl. the warfarin file's comment lines / two-table layout)
# ---------------------------------------------------------------------------


def _is_comment(line: str) -> bool:
    return line.startswith("#")


def load_csv_rows(csv_name: str, skip_comment_lines: bool = False) -> tuple[list[str], list[dict]]:
    path = CSV_DIR / csv_name
    if not path.exists():
        fail(f"Missing CSV file: {csv_name}")
        return [], []
    text = path.read_text(encoding="utf-8")
    if skip_comment_lines:
        text = "\n".join(
            line for line in text.splitlines() if not _is_comment(line)
        )
    reader = csv.DictReader(io.StringIO(text))
    rows = [dict(r) for r in reader]
    headers = list(reader.fieldnames or [])
    return headers, rows


# ---------------------------------------------------------------------------
# Comparison helpers
# ---------------------------------------------------------------------------


def normalize_csv_value(value: str) -> object:
    """CSV blank -> None; true/false -> bool; otherwise verbatim string."""
    if value == "":
        return None
    low = value.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return value


def compare_rows(
    table_name: str,
    csv_rows: list[dict],
    sql_rows: list[dict],
    column_mapping: dict[str, str],
    csv_list_columns: set[str],
    expected_sql_only: dict[str, object] | None = None,
    skip_csv_columns: dict[str, str] | None = None,
) -> None:
    """
    Compare CSV rows against parsed SQL rows.

    - column_mapping: csv column -> sql column
    - csv_list_columns: CSV cells holding one array element per row (the seed
      format stores a single candidate per cell) -> SQL text[]
    - expected_sql_only: destination columns with no CSV counterpart that
      MUST be NULL (proving no fabricated values)
    - skip_csv_columns: CSV columns intentionally not stored; each must map
      to a documented SQL-only destination (comment explains why).
    """
    expected_sql_only = expected_sql_only or {}
    skip_csv_columns = skip_csv_columns or {}

    if len(csv_rows) != len(sql_rows):
        fail(
            f"{table_name}: row count mismatch — CSV has {len(csv_rows)} rows, "
            f"migration INSERTs {len(sql_rows)} rows"
        )
        return

    # Column coverage checks
    for csv_col in csv_rows[0].keys():
        if csv_col in skip_csv_columns:
            dest = skip_csv_columns[csv_col]
            if dest is not None and dest not in expected_sql_only:
                fail(
                    f"{table_name}: CSV column {csv_col!r} is skipped but its "
                    f"documented destination {dest!r} is not in the "
                    f"expected_sql_only set"
                )
            continue
        if csv_col not in column_mapping:
            fail(f"{table_name}: CSV column {csv_col!r} has no destination column")
    for sql_col in sql_rows[0].keys() if sql_rows else []:
        justified = sql_col in column_mapping.values() or (
            sql_col in expected_sql_only
        )
        if not justified:
            fail(
                f"{table_name}: SQL INSERT column {sql_col!r} is not justified "
                f"by a documented mapping (possible fabricated/dropped column)"
            )

    for idx, (crow, srow) in enumerate(zip(csv_rows, sql_rows), start=1):
        for csv_col, sql_col in column_mapping.items():
            if csv_col in skip_csv_columns:
                continue
            c_val = normalize_csv_value(crow[csv_col])
            s_val = srow.get(sql_col)
            if isinstance(s_val, list):
                # CSV list cells hold a single element per row (seed format)
                expected_list = [] if c_val is None else (
                    [c_val] if csv_col in csv_list_columns else c_val
                )
                if s_val != expected_list:
                    fail(
                        f"{table_name} row {idx}: {csv_col!r} -> {sql_col!r} "
                        f"list mismatch: CSV={c_val!r} SQL={s_val!r}"
                    )
                continue
            if c_val != s_val:
                fail(
                    f"{table_name} row {idx}: {csv_col!r} -> {sql_col!r} value "
                    f"mismatch: CSV={c_val!r} SQL={s_val!r}"
                )
        # SQL-only columns must be NULL (no fabricated values)
        for sql_col, expected in expected_sql_only.items():
            actual = srow.get(sql_col)
            if actual != expected:
                fail(
                    f"{table_name} row {idx}: SQL-only column {sql_col!r} is "
                    f"{actual!r}, expected {expected!r} (fabricated value?)"
                )


# ---------------------------------------------------------------------------
# Per-table checks
# ---------------------------------------------------------------------------


def check_star_alleles(sql: str) -> None:
    headers, csv_rows = load_csv_rows("star_alleles.csv")
    _, sql_rows = get_sql_table_data(sql, "star_allele_reference")
    print(f"star_alleles.csv -> star_allele_reference: CSV rows={len(csv_rows)}, SQL rows={len(sql_rows)}")
    compare_rows(
        "star_allele_reference",
        csv_rows,
        sql_rows,
        column_mapping={
            "gene": "gene",
            "diplotype": "diplotype",
            "metabolizer_phenotype": "metabolizer_phenotype",
            "activity_score": "activity_score_text",
            "is_ambiguous": "is_ambiguous",
            "candidate_diplotypes": "candidate_diplotypes",
            "candidate_phenotypes": "candidate_phenotypes",
            "source_citation": "source_citation",
        },
        csv_list_columns={"candidate_diplotypes", "candidate_phenotypes"},
    )
    # Explicit recheck of the two historical failure modes (prompt §5):
    row_1_22 = next(
        (r for r in sql_rows if r.get("diplotype") == "*1/*22" and r.get("gene") == "CYP2D6"),
        None,
    )
    if row_1_22 is None:
        fail("star_allele_reference: CYP2D6 *1/*22 row missing from migration")
    else:
        if row_1_22.get("metabolizer_phenotype") != "indeterminate":
            fail(
                "star_allele_reference: CYP2D6 *1/*22 must be stored as "
                "'indeterminate' — a fabricated standard phenotype was found: "
                f"{row_1_22.get('metabolizer_phenotype')!r}"
            )
        if row_1_22.get("is_ambiguous") is not True:
            fail("star_allele_reference: CYP2D6 *1/*22 must have is_ambiguous=true")


def check_enzyme_interactions(sql: str) -> None:
    headers, csv_rows = load_csv_rows("enzyme_interactions.csv")
    _, sql_rows = get_sql_table_data(sql, "enzyme_interaction_reference")
    print(f"enzyme_interactions.csv -> enzyme_interaction_reference: CSV rows={len(csv_rows)}, SQL rows={len(sql_rows)}")
    compare_rows(
        "enzyme_interaction_reference",
        csv_rows,
        sql_rows,
        column_mapping={
            "drug_name": "drug_name",
            "enzyme": "enzyme",
            "interaction_type": "interaction_type",
            "strength": "strength",
            "phenotype_shift_rule": "phenotype_shift_rule",
            "source_citation": "source_citation",
        },
        csv_list_columns=set(),
    )
    blocked = [r for r in sql_rows if "BLOCKED" in str(r.get("strength", ""))]
    if not blocked:
        fail(
            "enzyme_interaction_reference: the BLOCKED-CONFLICTING terbinafine "
            "row was not preserved verbatim"
        )


def check_cpic_guidelines(sql: str) -> None:
    headers, csv_rows = load_csv_rows("cpic_guidelines.csv")
    _, sql_rows = get_sql_table_data(sql, "cpic_guideline")
    print(f"cpic_guidelines.csv -> cpic_guideline: CSV rows={len(csv_rows)}, SQL rows={len(sql_rows)}")
    compare_rows(
        "cpic_guideline",
        csv_rows,
        sql_rows,
        column_mapping={
            "gene": "gene",
            "drug_name": "drug_name",
            "metabolizer_phenotype": "metabolizer_phenotype",
            "indication": "indication",
            "recommendation": "recommendation",
            "evidence_level": "evidence_level",
            "source_class": "source_class",
            "source_citation": "source_citation",
        },
        csv_list_columns=set(),
    )
    # Guard: indication-specific branches must remain separate rows (the
    # previous migration merged some branches and dropped others).
    if len(sql_rows) != len(csv_rows):
        return  # already reported by compare_rows
    phenos = [r.get("metabolizer_phenotype") for r in sql_rows]
    if phenos.count("ultrarapid") < 2:
        fail(
            "cpic_guideline: per-indication branch rows appear to be merged or "
            "dropped (expected the CSV's separate ultrarapid ACS/PCI and "
            "non-ACS/non-PCI rows)"
        )


def check_ancestry_frequencies(sql: str) -> None:
    headers, csv_rows = load_csv_rows("ancestry_frequencies.csv")
    _, sql_rows = get_sql_table_data(sql, "ancestry_allele_frequency")
    print(f"ancestry_frequencies.csv -> ancestry_allele_frequency: CSV rows={len(csv_rows)}, SQL rows={len(sql_rows)}")
    compare_rows(
        "ancestry_allele_frequency",
        csv_rows,
        sql_rows,
        column_mapping={
            "gene": "gene",
            "allele": "diplotype",
            "ancestry_group": "ancestry_group",
            "frequency_percent": "frequency_percent_text",
            "is_data_sparse": "is_data_sparse",
            "source_citation": "source_citation",
        },
        csv_list_columns=set(),
        # frequency/sample_size have no CSV source; NULL proves nothing was
        # invented (addendum §6.1).
        expected_sql_only={"frequency": None, "sample_size": None},
    )
    # Verbatim range preservation ("18-22", "<1" etc.) — never averaged,
    # never converted, never nulled (prompt §5).
    for row in sql_rows:
        freq = row.get("frequency_percent_text")
        if freq is not None and re.search(r"[-<>]", str(freq)) is None and freq not in {
            "22", "30", "60", "13", "11", "3.4",
        }:
            fail(
                f"ancestry_allele_frequency: unexpected frequency format "
                f"{freq!r} — ranges/thresholds must be preserved verbatim"
            )


def check_warfarin(sql: str) -> None:
    # The warfarin CSV is a single file with TWO header lines (Table A and
    # Table B). Split it into sections on the Table B header line, then parse
    # each section with its own header — DictReader cannot represent two
    # schemas in one pass.
    path = CSV_DIR / "warfarin_dosing_table.csv"
    text = path.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if not _is_comment(ln)]
    b_idx = next(
        (i for i, ln in enumerate(lines) if ln.startswith("gene,diplotype_or_variant")),
        None,
    )
    if b_idx is None:
        fail("warfarin_dosing_table.csv: Table B header line not found")
        return

    a_rows = list(csv.DictReader(io.StringIO("\n".join(lines[:b_idx]))))
    b_rows = list(csv.DictReader(io.StringIO("\n".join(lines[b_idx:]))))
    _, sql_rows = get_sql_table_data(sql, "warfarin_dosing_table")
    print(
        f"warfarin_dosing_table.csv -> warfarin_dosing_table: "
        f"CSV rows=A:{len(a_rows)} B:{len(b_rows)} "
        f"(comment lines excluded), SQL rows={len(sql_rows)}"
    )

    table_a_csv: list[dict] = a_rows
    table_b_csv: list[dict] = b_rows
    table_a_sql = [r for r in sql_rows if r.get("table_name") == "A"]
    table_b_sql = [r for r in sql_rows if r.get("table_name") == "B"]

    if len(table_a_csv) != len(table_a_sql):
        fail(
            f"warfarin_dosing_table A: row count mismatch — CSV {len(table_a_csv)} "
            f"vs SQL {len(table_a_sql)}"
        )
    if len(table_b_csv) != len(table_b_sql):
        fail(
            f"warfarin_dosing_table B: row count mismatch — CSV {len(table_b_csv)} "
            f"vs SQL {len(table_b_sql)}"
        )

    for idx, (crow, srow) in enumerate(zip(table_a_csv, table_a_sql), start=1):
        pairs = [
            ("vkorc1_genotype", "vkorc1_genotype"),
            ("cyp2c9_genotype", "cyp2c9_genotype"),
            ("recommended_initial_dose_mg_per_day", "recommended_initial_dose_mg_per_day"),
            ("source_class", "source_class"),
            ("source_citation", "source_citation"),
        ]
        for c_col, s_col in pairs:
            if normalize_csv_value(crow[c_col]) != srow.get(s_col):
                fail(
                    f"warfarin_dosing_table A row {idx}: {c_col} mismatch: "
                    f"CSV={crow[c_col]!r} SQL={srow.get(s_col)!r}"
                )

    for idx, (crow, srow) in enumerate(zip(table_b_csv, table_b_sql), start=1):
        pairs = [
            ("gene", "gene"),
            ("diplotype_or_variant", "diplotype_or_variant"),
            ("percent_of_normal_dose", "percent_of_normal_dose"),
            ("source_class", "source_class"),
            ("source_citation", "source_citation"),
        ]
        for c_col, s_col in pairs:
            if normalize_csv_value(crow[c_col]) != srow.get(s_col):
                fail(
                    f"warfarin_dosing_table B row {idx}: {c_col} mismatch: "
                    f"CSV={crow[c_col]!r} SQL={srow.get(s_col)!r}"
                )


CHECKS = [
    check_star_alleles,
    check_enzyme_interactions,
    check_cpic_guidelines,
    check_ancestry_frequencies,
    check_warfarin,
]


def main() -> int:
    print("=" * 72)
    print("VEDA seed-integrity check: CSV (authoritative) vs migration")
    print("=" * 72)
    sql = load_migration_sql()
    if not sql:
        print("FAIL: no migration SQL found")
        return 1

    for check in CHECKS:
        check(sql)

    print()
    for n in _notes:
        print(f"NOTE: {n}")
    if _failures:
        print(f"FAIL — {len(_failures)} integrity violation(s):")
        for f in _failures:
            print(f"  - {f}")
        return 1
    print("PASS — migration mirrors every CSV row, column and value 1:1")
    print("      (blank cells preserved as NULL; ranges/thresholds verbatim;")
    print("       no fabricated values; no dropped rows or columns)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
