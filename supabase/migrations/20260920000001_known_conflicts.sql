-- Migration: 20260920000001_known_conflicts.sql
-- Purpose: Create the known_conflicts reference table and seed it with the
--          sourced conflict row from /supabase/seed-data/known_conflicts.csv.
--
-- This table implements evidence-conflict detection as a lookup table with a
-- hard-block rule. It is NOT a machine-learning model, corpus, or retrieval
-- system. Any query that touches a (gene, entity) pair present here triggers
-- a 409 conflicting_source_data response — no phenotype or recommendation is
-- computed (API_SPEC.md §409).
--
-- Schema fields map 1:1 to the CSV columns. No value is inferred, rounded, or
-- normalised (engineering rule 1). Blank cells → NULL (none in this seed).
--
-- Sources documented in /supabase/seed-data/SOURCES.md and inline below.

-- ============================================================
-- Table definition
-- ============================================================

create table known_conflicts (
    id uuid primary key default gen_random_uuid(),
    -- Gene this conflict pertains to (e.g. 'CYP2D6', 'CYP2C19').
    gene text not null,
    -- The drug name OR diplotype string that is disputed. The combination of
    -- (gene, entity) is the lookup key used at request time. A drug entity
    -- (e.g. 'terbinafine') is matched against active_medications; a diplotype
    -- entity (e.g. '*2/*17') is matched against genotype_input.
    entity text not null,
    -- Human-readable description of the conflict. Carried verbatim from the
    -- audit finding; never a generated or inferred summary.
    conflict_description text not null,
    -- Source A: citation and position.
    source_a text not null,
    source_a_position text not null,
    -- Source B: citation and position.
    source_b text not null,
    source_b_position text not null,
    -- Resolution status. Currently always 'unresolved'. A future row with
    -- status='resolved' would allow the hard-block to be lifted data-side
    -- without a code change — only unresolved rows trigger the block.
    status text not null check (status in ('unresolved', 'resolved')),
    -- ISO-8601 date the conflict was first flagged (from the audit).
    date_flagged date not null,
    created_at timestamptz not null default now()
);

-- RLS: public read-only (same policy as all other reference tables per
-- DATABASE_SCHEMA.md and engineering rule 6).
alter table known_conflicts enable row level security;

create policy "reference_read_only" on known_conflicts
    for select using (true);

-- ============================================================
-- Seed data — verbatim from known_conflicts.csv (1 row)
-- ============================================================

insert into known_conflicts
    (gene, entity, conflict_description,
     source_a, source_a_position,
     source_b, source_b_position,
     status, date_flagged)
values
(
    'CYP2D6',
    'terbinafine',
    'Inhibition strength classification conflict for terbinafine as a CYP2D6 inhibitor: one source classifies it as strong while another (Flockhart-derived) classifies it as moderate. The classification determines whether a patient''s activity score is zeroed (strong rule) or halved (moderate rule) — a clinically significant difference.',
    'NCT04886518 clinical trial protocol Appendix E',
    'Classifies terbinafine as a strong CYP2D6 inhibitor.',
    'PMC12246248 (Flockhart-derived Cytochrome P450 Drug Interaction Table)',
    'Classifies terbinafine as a moderate CYP2D6 inhibitor.',
    'unresolved',
    '2026-09-11'
);
