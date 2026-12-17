-- Migration: 20260910000000_baseline_schema.sql
-- Purpose: Create the baseline VEDA schema and its Row Level Security policies.
--
-- WHY THIS FILE EXISTS
-- --------------------
-- DATABASE_SCHEMA.md defines the baseline tables, the RLS enablement and the
-- four access policies. Until now that SQL existed ONLY in the markdown file,
-- while the committed migration `20260910000001_seed_reference_data.sql`
-- assumed the tables already existed (it alters their constraints and inserts
-- into them). The result was a migration set that could not be applied to an
-- empty database: `supabase db push` would fail on the first
-- `alter table star_allele_reference ...`.
--
-- engineering rule 10 requires every schema change to live in a committed
-- migration, never only in documentation or a dashboard. This migration is the
-- executable form of DATABASE_SCHEMA.md's baseline block, and it runs BEFORE
-- the seed migration (lower timestamp).
--
-- TWO-STEP EVOLUTION IS DELIBERATE
-- --------------------------------
-- This file is the *documented baseline*, not the final schema. The seed
-- migration applies the adjustments that DATA_MODEL_ADDENDUM.md requires to
-- represent the authoritative CSVs without information loss:
--   * star_allele_reference.activity_score_text / candidate_diplotypes /
--     candidate_phenotypes, and the extended metabolizer_phenotype check
--     (adds the sourced 'indeterminate' state);
--   * enzyme_interaction_reference.phenotype_shift_rule, and the extended
--     strength check (admits the verbatim 'BLOCKED-CONFLICTING' marker);
--   * cpic_guideline.indication / source_class;
--   * ancestry_allele_frequency.frequency_percent_text;
--   * the warfarin_dosing_table (Table A + Table B) and its RLS policy.
-- The baseline check constraints are therefore created with the names the seed
-- migration drops, so that `drop constraint if exists` targets exactly these:
--   star_allele_reference_metabolizer_phenotype_check
--   enzyme_interaction_reference_strength_check
--
-- Every statement is idempotent (`if not exists` / `drop ... if exists`), so
-- applying this file to a project that already has the schema is a no-op
-- rather than an error.
--
-- Source: DATABASE_SCHEMA.md (baseline SQL block). Reference data itself is
-- seeded by 20260910000001_seed_reference_data.sql from supabase/seed-data/.

-- ============================================================
-- 1. Reference data: star allele -> phenotype mapping
-- ============================================================

create table if not exists star_allele_reference (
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

-- ============================================================
-- 2. Reference data: enzyme-drug interaction strengths
-- ============================================================

create table if not exists enzyme_interaction_reference (
    id uuid primary key default gen_random_uuid(),
    drug_name text not null,
    enzyme text not null,
    interaction_type text not null check (interaction_type in ('inhibitor', 'inducer')),
    strength text not null check (strength in ('weak', 'moderate', 'strong')),
    source_citation text not null,
    created_at timestamptz not null default now()
);

-- ============================================================
-- 3. Reference data: CPIC gene-drug dosing guidelines
-- ============================================================

create table if not exists cpic_guideline (
    id uuid primary key default gen_random_uuid(),
    gene text not null,
    drug_name text not null,
    metabolizer_phenotype text not null,
    recommendation text not null,
    evidence_level text not null,
    source_citation text not null,
    created_at timestamptz not null default now()
);

-- ============================================================
-- 4. Reference data: population allele frequency
-- ============================================================

create table if not exists ancestry_allele_frequency (
    id uuid primary key default gen_random_uuid(),
    gene text not null,
    diplotype text not null,
    ancestry_group text not null,
    frequency numeric,
    sample_size integer,
    is_data_sparse boolean not null default false,
    source_citation text not null
);

-- ============================================================
-- 5. Query audit log
--    Stores no directly identifying patient information; scoped to the
--    authenticated session via RLS (PRIVACY.md).
--    NOTE: this is the only table that references auth.users, so this
--    migration is Supabase-specific by design (TECH_STACK.md).
-- ============================================================

create table if not exists query_log (
    id uuid primary key default gen_random_uuid(),
    user_id uuid references auth.users(id),
    genotype_input jsonb not null,
    medication_list jsonb not null,
    effective_result jsonb not null,
    confidence_level text not null,
    created_at timestamptz not null default now()
);

-- ============================================================
-- 6. Row Level Security
--    Every table is RLS-protected with a default-deny posture: nothing is
--    readable or writable unless a policy grants it. The service-role key is
--    never exposed client-side and is never used to route around these
--    policies for convenience (docs/ENGINEERING_RULES.md Rules #6 and #7).
-- ============================================================

alter table star_allele_reference enable row level security;
alter table enzyme_interaction_reference enable row level security;
alter table cpic_guideline enable row level security;
alter table ancestry_allele_frequency enable row level security;
alter table query_log enable row level security;

-- Reference tables: public read-only. There is deliberately NO insert/update/
-- delete policy: reference data changes only through these migrations.
drop policy if exists "reference_read_only" on star_allele_reference;
create policy "reference_read_only" on star_allele_reference
    for select using (true);

drop policy if exists "reference_read_only" on enzyme_interaction_reference;
create policy "reference_read_only" on enzyme_interaction_reference
    for select using (true);

drop policy if exists "reference_read_only" on cpic_guideline;
create policy "reference_read_only" on cpic_guideline
    for select using (true);

drop policy if exists "reference_read_only" on ancestry_allele_frequency;
create policy "reference_read_only" on ancestry_allele_frequency
    for select using (true);

-- Query log: a session may read and append only its OWN rows.
drop policy if exists "own_queries_only" on query_log;
create policy "own_queries_only" on query_log
    for select using (auth.uid() = user_id);

drop policy if exists "insert_own_queries_only" on query_log;
create policy "insert_own_queries_only" on query_log
    for insert with check (auth.uid() = user_id);
