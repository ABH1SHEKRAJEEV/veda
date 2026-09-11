# DATABASE_SCHEMA.md — VEDA

Hosted on Supabase (PostgreSQL). All tables sit behind Row Level Security. Schema changes go through committed migration files in `/supabase/migrations` — never manual dashboard edits.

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
