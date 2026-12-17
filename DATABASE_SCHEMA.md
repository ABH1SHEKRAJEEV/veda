# DATABASE_SCHEMA.md — VEDA

Hosted on Supabase (PostgreSQL). All tables sit behind Row Level Security. Schema changes go through committed migration files in `/supabase/migrations` — never manual dashboard edits.

> **Executable, not just documented.** The baseline SQL below lives in the
> committed migration `supabase/migrations/20260910000000_baseline_schema.sql`
> (idempotent), which runs before `20260910000001_seed_reference_data.sql`.
> A fresh project can therefore be provisioned from the migration directory
> alone: `supabase db push`. `backend/tests/test_foundation_regression.py::
> TestSchemaAndRlsAreCommittedMigrations` fails if any table is created
> without RLS enablement or without a policy, and if any reference table gains
> a write policy.

```sql
-- Reference data: star allele -> phenotype mapping
create table star_allele_reference (
    id uuid primary key default gen_random_uuid(),
    gene text not null,
    diplotype text not null,
    metabolizer_phenotype text not null check (
        metabolizer_phenotype in ('poor', 'intermediate', 'normal', 'rapid', 'ultrarapid')
    ),
    is_ambiguous boolean not null default false,
    ambiguous_alternatives text[],
    source_citation text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- Reference data: enzyme-drug interaction strengths (for phenoconversion)
create table enzyme_interaction_reference (
    id uuid primary key default gen_random_uuid(),
    drug_name text not null,
    enzyme text not null,
    interaction_type text not null check (interaction_type in ('inhibitor', 'inducer')),
    strength text not null check (strength in ('weak', 'moderate', 'strong')),
    source_citation text not null,
    created_at timestamptz not null default now()
);

-- Reference data: CPIC gene-drug dosing guidelines
create table cpic_guideline (
    id uuid primary key default gen_random_uuid(),
    gene text not null,
    drug_name text not null,
    metabolizer_phenotype text not null,
    recommendation text not null,
    evidence_level text not null,
    source_citation text not null,
    created_at timestamptz not null default now()
);

-- Reference data: population allele frequency (for ancestry-confidence flagging)
create table ancestry_allele_frequency (
    id uuid primary key default gen_random_uuid(),
    gene text not null,
    diplotype text not null,
    ancestry_group text not null,
    frequency numeric,
    sample_size integer,
    is_data_sparse boolean not null default false,
    source_citation text not null
);

-- Query audit log (no raw genomic identifiers stored beyond session scope)
create table query_log (
    id uuid primary key default gen_random_uuid(),
    user_id uuid references auth.users(id),
    genotype_input jsonb not null,
    medication_list jsonb not null,
    effective_result jsonb not null,
    confidence_level text not null,
    created_at timestamptz not null default now()
);

-- Enable RLS on every table
alter table star_allele_reference enable row level security;
alter table enzyme_interaction_reference enable row level security;
alter table cpic_guideline enable row level security;
alter table ancestry_allele_frequency enable row level security;
alter table query_log enable row level security;

-- Reference tables: public read-only, no writes from client
create policy "reference_read_only" on star_allele_reference
    for select using (true);
create policy "reference_read_only" on enzyme_interaction_reference
    for select using (true);
create policy "reference_read_only" on cpic_guideline
    for select using (true);
create policy "reference_read_only" on ancestry_allele_frequency
    for select using (true);

-- Query log: users can only see their own queries
create policy "own_queries_only" on query_log
    for select using (auth.uid() = user_id);
create policy "insert_own_queries_only" on query_log
    for insert with check (auth.uid() = user_id);
```

## Notes

- All reference tables are populated via version-controlled Supabase migrations, never manual dashboard edits (AGENTS.md Rule #10).
- No table stores directly identifying patient information — `query_log` stores only genotype/medication inputs and derived results, scoped to the authenticated session's `user_id`.
- The service-role key (which bypasses RLS) is never used by the frontend and only used server-side where absolutely necessary, per `SECURITY.md`.

## Reconciliation note (foundation audit)

The SQL above is the baseline schema, committed as migration
`20260910000000_baseline_schema.sql`. Migration `20260910000001` then adds the
following columns/table so the authoritative CSVs (and
`DATA_MODEL_ADDENDUM.md`, which wins where it conflicts with this file) are
represented **without information loss**. `verify_seed.py` enforces the 1:1
CSV↔migration correspondence:

- `star_allele_reference`: `activity_score_text text` (verbatim CPIC activity
  score, incl. the `>2.25` range form and NULL where the source is blank),
  plus `candidate_diplotypes text[]` / `candidate_phenotypes text[]`
  (addendum §1 structured ambiguity). The phenotype check constraint is
  extended with `indeterminate` — a sourced CPIC state (CYP2D6 `*1/*22`),
  which downstream code MUST hard-block (addendum §1); it is not a guessed
  standard band.
- `enzyme_interaction_reference`: `phenotype_shift_rule text` (addendum §2
  machine-readable rule column; also carries the verbatim
  `BLOCKED-CONFLICTING` terbinafine marker, which the strength check
  constraint admits explicitly).
- `cpic_guideline`: `indication text` (addendum §3 — required for pairs with
  indication-specific branches) and `source_class text` (addendum §4).
- `ancestry_allele_frequency`: `frequency_percent_text text` (verbatim string
  ranges such as `18-22` / `<1`; addendum §6.1). `frequency` / `sample_size`
  stay NULL — no cited source provides numeric values.
- `warfarin_dosing_table` (new table, addendum §5): 19 Table A rows (FDA
  mg/day matrix, `source_class=fda_label`) + 7 Table B rows (DPWG percentage
  reductions, `source_class=dpwg_guideline`), distinguished by
  `table_name in ('A','B')`. The two tables are never merged into one number
  without `source_class='computed_from_dpwg'` labeling. RLS: public
  read-only, same as the other reference tables.
