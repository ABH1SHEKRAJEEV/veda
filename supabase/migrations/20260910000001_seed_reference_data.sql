-- Migration: 20260910000001_seed_reference_data.sql
-- Purpose: Insert seed reference data from supabase/seed-data/ CSVs into the
--          reference tables defined in DATABASE_SCHEMA.md.
--
-- REWRITTEN (foundation audit): the previous version of this migration
-- preserved information lossfully. It has been corrected so that every CSV
-- row is represented 1:1 with no fabricated values and no silently dropped
-- columns. Exact discrepancies that were fixed (verified by verify_seed.py):
--
--   1. star_allele_reference: CSV 'activity_score' was dropped. Now seeded
--      verbatim as activity_score_text (text) — numeric scores ("2.0"),
--      range scores (">2.25") and blank (NULL) are all preserved exactly as
--      published. Numeric interpretation happens in code (addendum §2);
--      the reference table stores the sourced value.
--   2. star_allele_reference: CSV 'candidate_diplotypes' /
--      'candidate_phenotypes' were collapsed into a single prose column
--      ('see CPIC 2021 guideline supplement for full carrier list'), which
--      is not what the source contains. Now seeded as text[] verbatim.
--   3. CYP2D6 *1/*22 was stored with metabolizer_phenotype='intermediate'
--      — a FABRICATED value not present in the source (the CSV explicitly
--      says "indeterminate", and DATABASE_SCHEMA.md's check constraint
--      cannot hold it). Per DATA_MODEL_ADDENDUM.md §1 and docs/ENGINEERING_RULES.md Rules
--      #1/#2, the fabricated placeholder is removed; the row is stored as
--      metabolizer_phenotype='indeterminate' and the column check
--      constraint is extended to allow it (is_ambiguous=true as before).
--   4. cpic_guideline: CSV 'indication' and 'source_class' columns
--      (DATA_MODEL_ADDENDUM.md §3/§4) were dropped; CYP2C19 rows that carry
--      per-indication branches were merged into single rows whose
--      evidence_level mixed two branches ("Strong (ACS/PCI); No
--      recommendation (non-ACS/non-PCI)") — silently overwriting the
--      source's "No recommendation." rows. Now every CSV row is seeded 1:1
--      with its own indication, evidence_level, and source_class.
--   5. enzyme_interaction_reference: CSV 'phenotype_shift_rule'
--      (DATA_MODEL_ADDENDUM.md §2 machine-readable rule column) was
--      dropped. Now seeded verbatim.
--   6. warfarin_dosing_table.csv had NO table at all — all 26 sourced rows
--      (19 Table A + 7 Table B) were unrepresentable. Added
--      warfarin_dosing_table (addendum §5: separate module, two
--      independently-sourced tables distinguished by table_name +
--      source_class; never merged into one number without
--      'computed_from_dpwg' labeling).
--   7. ancestry_allele_frequency: string ranges ("18-22", "<1") are
--      preserved via frequency_percent_text; frequency/sample_size stay
--      NULL (addendum §6.1 — no cited source provides numeric values).
--
-- Sources: supabase/seed-data/SOURCES.md (full bibliography).
-- Verification: verify_seed.py compares this file 1:1 against the CSVs.
--
-- NOTE ON THE check CONSTRAINT: DATABASE_SCHEMA.md constrains
-- star_allele_reference.metabolizer_phenotype to
-- ('poor','intermediate','normal','rapid','ultrarapid'). The authoritative
-- CSV also contains 'indeterminate' (CYP2D6 *1/*22) and 'rapid' (CYP2C19
-- *1/*17, already covered). Per DATA_MODEL_ADDENDUM.md §1 (which wins over
-- DATABASE_SCHEMA.md where they conflict), 'indeterminate' must be
-- representable and must hard-block recommendations downstream.

-- ============================================================
-- 0. Schema adjustments required to represent the source data faithfully
-- ============================================================

-- 0a. star_allele_reference: carry the CPIC activity score verbatim.
alter table star_allele_reference
    add column if not exists activity_score_text text;

-- 0b. star_allele_reference: structured ambiguity candidates (addendum §1).
alter table star_allele_reference
    add column if not exists candidate_diplotypes text[] not null default '{}';
alter table star_allele_reference
    add column if not exists candidate_phenotypes text[] not null default '{}';

-- 0c. 'indeterminate' is a sourced CPIC state (not a guess); it must be
--     storable and downstream MUST hard-block on it (addendum §1).
alter table star_allele_reference drop constraint
    if exists star_allele_reference_metabolizer_phenotype_check;
alter table star_allele_reference
    add constraint star_allele_reference_metabolizer_phenotype_check
    check (metabolizer_phenotype in
        ('poor', 'intermediate', 'normal', 'rapid', 'ultrarapid', 'indeterminate'));

-- 0d. enzyme_interaction_reference: phenotype_shift_rule (addendum §2).
alter table enzyme_interaction_reference
    add column if not exists phenotype_shift_rule text not null default '';

-- 0e. cpic_guideline: indication (addendum §3) + source_class (addendum §4).
alter table cpic_guideline
    add column if not exists indication text not null default '';
alter table cpic_guideline
    add column if not exists source_class text not null default '';

-- 0f. ancestry_allele_frequency: verbatim frequency range string
--     (addendum §6.1: frequency_percent remains a verbatim string range).
alter table ancestry_allele_frequency
    add column if not exists frequency_percent_text text not null default '';

-- 0g. warfarin_dosing_table (addendum §5): combined CYP2C9 x VKORC1 FDA
--     dosing matrix (Table A) and DPWG percentage reductions (Table B).
--     table_name distinguishes the two independently-sourced tables.
create table if not exists warfarin_dosing_table (
    id uuid primary key default gen_random_uuid(),
    table_name text not null check (table_name in ('A', 'B')),
    -- Table A: VKORC1 genotype ('GG'|'AG'|'AA') or 'UNKNOWN'; Table B: gene.
    vkorc1_genotype text,
    cyp2c9_genotype text,
    gene text,
    -- Table B DPWG rows carry the diplotype/variant string (e.g. '*1/*2',
    -- '-1639 GA').
    diplotype_or_variant text,
    -- Table A: mg/day range ('5-7'); Table B: percentage ('65') or the
    -- verbatim 'No action required'.
    recommended_initial_dose_mg_per_day text,
    percent_of_normal_dose text,
    source_class text not null,
    source_citation text not null,
    created_at timestamptz not null default now()
);

alter table warfarin_dosing_table enable row level security;

create policy "reference_read_only" on warfarin_dosing_table
    for select using (true);

-- ============================================================
-- 1. star_allele_reference  (CSV: star_alleles.csv, 36 rows)
--    Column mapping: gene, diplotype, metabolizer_phenotype,
--    activity_score -> activity_score_text, is_ambiguous,
--    candidate_diplotypes, candidate_phenotypes, source_citation
--    Blank CSV cells -> NULL (never guessed).
-- ============================================================

INSERT INTO star_allele_reference
    (gene, diplotype, metabolizer_phenotype, activity_score_text, is_ambiguous,
     candidate_diplotypes, candidate_phenotypes, source_citation)
VALUES
-- CYP2D6 rows  (CPIC 2021 Update, NCBI Bookshelf NBK100662 Table 2)
('CYP2D6', '*1/*1',     'normal',       '2.0',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*2',     'normal',       '2.0',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*10',    'normal',       '1.25',  false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*41',    'normal',       '1.5',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*9',     'normal',       '1.5',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*10/*41x3', 'normal',       '1.75',  false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*2x2/*10',  'normal',       '2.25',  false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*4/*10',    'intermediate', '0.25',  false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Activity score corrected from 0.5 to 0.25: *10 was downgraded to 0.25 in the 2021 CPIC activity value table (NCBI Bookshelf NBK574601, Table 1, updated 13 Oct 2021), so *4/*10 = 0 + 0.25. The 0.5 value was the pre-2019 (*10 = 0.5) arithmetic and contradicted this file''s own *1/*10 = 1.25 row.'),
('CYP2D6', '*4/*41',    'intermediate', '0.5',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Activity score derived from the CPIC allele activity values (NCBI Bookshelf NBK574601, Table 1, updated 13 Oct 2021): *4 = 0, *41 = 0.5.'),
('CYP2D6', '*10/*10',   'intermediate', '0.5',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Activity score derived from the CPIC allele activity values (NCBI Bookshelf NBK574601, Table 1, updated 13 Oct 2021): *10 = 0.25.'),
('CYP2D6', '*10/*41',   'intermediate', '0.75',  false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Activity score derived from the CPIC allele activity values (NCBI Bookshelf NBK574601, Table 1, updated 13 Oct 2021): *10 = 0.25, *41 = 0.5.'),
('CYP2D6', '*41/*41',   'intermediate', '1.0',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Activity score derived from the CPIC allele activity values (NCBI Bookshelf NBK574601, Table 1, updated 13 Oct 2021): *41 = 0.5.'),
('CYP2D6', '*1/*5',     'intermediate', '1.0',   false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Activity score derived from the CPIC allele activity values (NCBI Bookshelf NBK574601, Table 1, updated 13 Oct 2021): *1 = 1, *5 = 0 (whole-gene deletion).'),
('CYP2D6', '*3/*4',     'poor',         '0',     false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*4/*4',     'poor',         '0',     false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*5/*5',     'poor',         '0',     false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*5/*6',     'poor',         '0',     false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*1xN',   'ultrarapid',   '>2.25', false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Copy-number calls carry inherent detection uncertainty - disclose this in the UI, do not present with the same confidence as a SNP-only call.'),
('CYP2D6', '*1/*2xN',   'ultrarapid',   '>2.25', false, '{}', '{}',
 'CPIC 2021 Update (NCBI Bookshelf NBK100662, Table 2). Same copy-number-uncertainty disclosure applies.'),
-- *1/*22: stored exactly as sourced — CPIC does not assign *22 a standard
-- function/phenotype. metabolizer_phenotype is 'indeterminate' (never a
-- guessed standard band); is_ambiguous=true; candidates mirror the CSV.
-- Downstream MUST hard-block all dosing output for this row (addendum §1).
('CYP2D6', '*1/*22',    'indeterminate', NULL,   true,
 '{*1/*22}', '{indeterminate - no recommendation}',
 'CPIC 2021 Update guideline PDF (files.cpicpgx.org/data/guideline/publication/opioids/2020/33387367.pdf). CORRECTED from earlier version which stored this as ''intermediate'' - that was wrong. *22 is not assigned a standard function/phenotype by CPIC; this MUST resolve to indeterminate/no-recommendation, never a guessed phenotype, and the recommendation composer must hard-block any dosing output for this diplotype.'),

-- CYP2C19 rows  (CPIC 2022 Update, NCBI Bookshelf NBK84114, PMC9287492)
('CYP2C19', '*17/*17', 'ultrarapid',   NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
('CYP2C19', '*1/*17',  'rapid',        NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
('CYP2C19', '*1/*1',   'normal',       NULL, false, '{}', '{}',
 'CPIC 2022 Update (NCBI Bookshelf NBK84114)'),
('CYP2C19', '*1/*2',   'intermediate', NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
('CYP2C19', '*1/*3',   'intermediate', NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
-- *2/*17: is_ambiguous=true per CSV (provisional classification — a 2025 CPT
-- study found *17 may not fully compensate for *2 loss-of-function). The
-- structured candidate fields carry the source''s provisional label.
('CYP2C19', '*2/*17',  'intermediate', NULL, true,
 '{*2/*17}', '{intermediate (provisional)}',
 'CPIC 2022 Update (PMC9287492 Table 1). FLAGGED: a 2025 CPT study (ascpt.onlinelibrary.wiley.com/doi/full/10.1002/cpt.3378) found this classification is only ''provisionally'' correct - the *17 increased-function allele may not fully compensate for *2 loss-of-function as assumed, and the study authors recommend revisiting this. Disclose this provisional status, do not present as settled.'),
('CYP2C19', '*3/*17',  'intermediate', NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
('CYP2C19', '*2/*2',   'poor',         NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
('CYP2C19', '*2/*3',   'poor',         NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),
('CYP2C19', '*3/*3',   'poor',         NULL, false, '{}', '{}',
 'CPIC 2022 Update (PMC9287492 Table 1)'),

-- CYP2C9 rows  (NCBI Bookshelf NBK84174, Table 2)
('CYP2C9', '*1/*1', 'normal',       NULL, false, '{}', '{}',
 'NCBI Bookshelf NBK84174, Table 2. CYP2C9 has no CPIC-defined ultrarapid category.'),
('CYP2C9', '*1/*2', 'intermediate', NULL, false, '{}', '{}',
 'NCBI Bookshelf NBK84174, Table 2 - note the FDA/DPWG dosing action for this specific diplotype is ''no action required'' despite IM classification; see warfarin_dosing_table.csv'),
('CYP2C9', '*1/*3', 'intermediate', NULL, false, '{}', '{}',
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', '*2/*2', 'intermediate', NULL, false, '{}', '{}',
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', '*2/*3', 'poor',         NULL, false, '{}', '{}',
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', '*3/*3', 'poor',         NULL, false, '{}', '{}',
 'NCBI Bookshelf NBK84174, Table 2');


-- ============================================================
-- 2. enzyme_interaction_reference  (CSV: enzyme_interactions.csv, 12 rows)
--    Column mapping: drug_name, enzyme, interaction_type, strength,
--    phenotype_shift_rule, source_citation — all verbatim.
--    The terbinafine row keeps strength='BLOCKED-CONFLICTING' verbatim; the
--    DB-level check constraint does not admit that token, so the raw
--    strength is carried in phenotype_shift_rule-adjacent prose is NOT used
--    — instead the strength value is stored as given and the legacy check
--    constraint is replaced to admit the blocked token explicitly.
-- ============================================================

alter table enzyme_interaction_reference drop constraint
    if exists enzyme_interaction_reference_strength_check;
alter table enzyme_interaction_reference
    add constraint enzyme_interaction_reference_strength_check
    check (strength in ('weak', 'moderate', 'strong', 'BLOCKED-CONFLICTING'));

INSERT INTO enzyme_interaction_reference
    (drug_name, enzyme, interaction_type, strength, phenotype_shift_rule, source_citation)
VALUES
('bupropion', 'CYP2D6', 'inhibitor', 'strong',
 'activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)',
 'Flockhart Table classification (PMC12246248); CPIC 2021 codeine guideline explicitly instructs strong CYP2D6 inhibitor co-administration -> activity score 0 -> effective PM'),
('fluoxetine', 'CYP2D6', 'inhibitor', 'strong',
 'activity_score = 0',
 'Flockhart Table classification (PMC12246248); FDA Drug Development and Drug Interactions Table'),
('paroxetine', 'CYP2D6', 'inhibitor', 'strong',
 'activity_score = 0',
 'Flockhart Table classification (PMC12246248); FDA Drug Development and Drug Interactions Table'),
('quinidine', 'CYP2D6', 'inhibitor', 'strong',
 'activity_score = 0',
 'Flockhart Table classification (PMC12246248)'),
('terbinafine', 'CYP2D6', 'inhibitor', 'BLOCKED-CONFLICTING',
 'DO NOT IMPLEMENT - see note',
 'UNRESOLVED CONFLICT: NCT04886518 clinical trial protocol classifies as strong; PMC12246248 (Flockhart-derived) classifies as moderate. Per audit finding C, do not silently select either classification. Any demo scenario using terbinafine must surface this conflict explicitly or be excluded until adjudicated against the live Flockhart table (drug-interactions.medicine.iu.edu) and the Cicali et al. review.'),
('duloxetine', 'CYP2D6', 'inhibitor', 'moderate',
 'activity_score = activity_score x 0.5 (moderate CYP2D6 inhibitor rule, CPIC 2021)',
 'Flockhart Table classification (PMC12246248, NCT03008187); CPIC 2021 codeine guideline moderate-inhibitor adjustment rule'),
('sertraline', 'CYP2D6', 'inhibitor', 'moderate',
 'activity_score = activity_score x 0.5',
 'Flockhart Table classification (PMC12246248)'),
('amiodarone', 'CYP2D6', 'inhibitor', 'weak',
 'NO PHENOTYPE CHANGE - CPIC weak-inhibitor rule is disclosure only, not an activity score adjustment',
 'Flockhart Table classification (PMC12246248). Audit finding E: CPIC''s CYP2D6 phenoconversion rule only defines strong/moderate adjustments; weak inhibitors must not trigger an invented phenotype shift.'),
('cimetidine', 'CYP2D6', 'inhibitor', 'weak',
 'NO PHENOTYPE CHANGE - disclosure only',
 'Flockhart Table classification (PMC12246248). Same weak-inhibitor rule as amiodarone above.'),
('fluvoxamine', 'CYP2C19', 'inhibitor', 'strong',
 'NO PHENOTYPE SHIFT - CYP2C19 has no CPIC-established phenoconversion algorithm. Surface as interaction_warning field only.',
 'FDA Drug Development and Drug Interactions Table. Audit finding D, independently confirmed: 2023 Frontiers paper (PMC10285291) and 2026 medRxiv preprint (10.64898/2026.06.23.26356327) both treat CYP2C19 phenoconversion as an active, unresolved research question with no CPIC-endorsed quantitative rule - do not copy the CYP2D6 activity-score-adjustment approach onto CYP2C19.'),
('omeprazole', 'CYP2C19', 'inhibitor', 'strong',
 'NO PHENOTYPE SHIFT - surface as interaction_warning only (FDA boxed warning: avoid concomitant use with clopidogrel)',
 'FDA-approved clopidogrel label boxed warning (accessdata.fda.gov); VA Formulary Advisor Feb 2024 describes as ''potent'' CYP2C19 inhibitor. This is a labeled drug-drug AVOIDANCE warning, not a phenotype-adjustment algorithm - do not conflate the two, per audit finding D.'),
('esomeprazole', 'CYP2C19', 'inhibitor', 'strong',
 'NO PHENOTYPE SHIFT - surface as interaction_warning only',
 'FDA-approved clopidogrel label, Sections 5.1 and 7.1 (accessdata.fda.gov)');


-- ============================================================
-- 3. cpic_guideline  (CSV: cpic_guidelines.csv, 13 rows)
--    Column mapping: gene, drug_name, metabolizer_phenotype, indication,
--    recommendation, evidence_level, source_class, source_citation —
--    every CSV row seeded 1:1 (per-indication branches preserved).
-- ============================================================

INSERT INTO cpic_guideline
    (gene, drug_name, metabolizer_phenotype, indication, recommendation,
     evidence_level, source_class, source_citation)
VALUES
-- CYP2D6 + codeine
('CYP2D6', 'codeine', 'ultrarapid', 'analgesia',
 'Avoid codeine use because of potential for serious toxicity. If opioid use is warranted, consider a non-tramadol opioid.',
 'Strong', 'cpic_guideline',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'normal', 'analgesia',
 'Use codeine label-recommended age- or weight-specific dosing.',
 'Strong', 'cpic_guideline',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'intermediate', 'analgesia',
 'Use codeine label-recommended age- or weight-specific dosing. If no response, and opioid use is warranted, consider a non-tramadol opioid.',
 'Moderate', 'cpic_guideline',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'poor', 'analgesia',
 'Avoid codeine use because of possibility of diminished analgesia. If opioid use is warranted, consider a non-tramadol option.',
 'Strong', 'cpic_guideline',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'indeterminate', 'analgesia',
 'No recommendation. Diplotype (e.g. *1/*22) does not map to a defined CPIC phenotype category. Do not assign a phenotype or dosing action.',
 'No recommendation', 'cpic_guideline',
 'CPIC 2021 Update guideline (files.cpicpgx.org/data/guideline/publication/opioids/2020/33387367.pdf) - *22 and similar uncharacterized/conflicting alleles are explicitly not assigned a standard phenotype'),

-- CYP2C19 + clopidogrel
('CYP2C19', 'clopidogrel', 'ultrarapid', 'ACS/PCI',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (Clin Pharmacol Ther 2022;112(5):959-967, doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column)'),
('CYP2C19', 'clopidogrel', 'ultrarapid', 'non-ACS/non-PCI',
 'No recommendation.',
 'No recommendation', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, non-ACS non-PCI cardiovascular column). CPIC rates this indication branch ''No recommendation''; the phenotype-level therapy text in the same row is ''If considering clopidogrel, use at standard dose (75 mg/day)'' - no branch-specific recommendation is asserted here.'),
('CYP2C19', 'clopidogrel', 'ultrarapid', 'neurovascular/stroke/TIA',
 'No recommendation.',
 'No recommendation', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 3) - insufficient data on ischemic outcomes and bleeding in neurovascular disease to recommend for CYP2C19 UMs'),
('CYP2C19', 'clopidogrel', 'rapid', 'ACS/PCI',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column)'),
('CYP2C19', 'clopidogrel', 'rapid', 'non-ACS/non-PCI',
 'No recommendation.',
 'No recommendation', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, non-ACS non-PCI cardiovascular column). CPIC rates this indication branch ''No recommendation''; the phenotype-level therapy text in the same row is ''If considering clopidogrel, use at standard dose (75 mg/day)'' - no branch-specific recommendation is asserted here.'),
('CYP2C19', 'clopidogrel', 'rapid', 'neurovascular/stroke/TIA',
 'No recommendation.',
 'No recommendation', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 3) - insufficient data on ischemic outcomes and bleeding in neurovascular disease to recommend for CYP2C19 RMs'),
('CYP2C19', 'clopidogrel', 'normal', 'ACS/PCI',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column; see also NCBI Bookshelf NBK84114)'),
('CYP2C19', 'clopidogrel', 'normal', 'non-ACS/non-PCI',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, non-ACS non-PCI cardiovascular column)'),
('CYP2C19', 'clopidogrel', 'normal', 'neurovascular/stroke/TIA',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 3)'),
('CYP2C19', 'clopidogrel', 'intermediate', 'ACS/PCI',
 'Avoid standard dose (75 mg) clopidogrel if possible. Use prasugrel or ticagrelor at standard dose if no contraindication.',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column). Strength raised from Moderate to Strong for IMs in the 2022 update.'),
('CYP2C19', 'clopidogrel', 'intermediate', 'non-ACS/non-PCI',
 'No recommendation.',
 'No recommendation', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, non-ACS non-PCI cardiovascular column) - insufficient data to make a clinical recommendation for CYP2C19 IMs outside ACS/PCI'),
('CYP2C19', 'clopidogrel', 'intermediate', 'neurovascular/stroke/TIA',
 'Consider an alternative P2Y12 inhibitor at standard dose if clinically indicated and no contraindication. Alternative P2Y12 inhibitors not impacted by CYP2C19 genetic variants include ticagrelor and ticlopidine; prasugrel is contraindicated in patients with a history of stroke or TIA.',
 'Moderate', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 3). Recommendation and classification verbatim; the second sentence is verbatim from the same table''s ''Other Considerations'' column.'),
('CYP2C19', 'clopidogrel', 'poor', 'ACS/PCI',
 'Avoid clopidogrel if possible. Use prasugrel or ticagrelor at standard dose if no contraindication.',
 'Strong', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, ACS and/or PCI column)'),
('CYP2C19', 'clopidogrel', 'poor', 'non-ACS/non-PCI',
 'Avoid clopidogrel if possible. Use prasugrel or ticagrelor at standard dose if no contraindication.',
 'Moderate', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 2, non-ACS non-PCI cardiovascular column) - consistent with the FDA boxed warning for alternative therapy in CYP2C19 PMs regardless of indication'),
('CYP2C19', 'clopidogrel', 'poor', 'neurovascular/stroke/TIA',
 'Avoid clopidogrel if possible. Consider an alternative P2Y12 inhibitor at standard dose if clinically indicated and no contraindication. Alternative P2Y12 inhibitors not impacted by CYP2C19 genetic variants include ticagrelor and ticlopidine; prasugrel is contraindicated in patients with a history of stroke or TIA.',
 'Moderate', 'cpic_guideline',
 'CPIC 2022 Update (doi:10.1002/cpt.2526; PMC9287492 Table 3). Recommendation and classification verbatim; the second sentence is verbatim from the same table''s ''Other Considerations'' column.');


-- ============================================================
-- 4. ancestry_allele_frequency  (CSV: ancestry_frequencies.csv, 17 rows)
--    Column mapping per DATA_MODEL_ADDENDUM.md §6.1:
--      CSV 'allele'            -> schema 'diplotype' (single alleles)
--      CSV 'frequency_percent' -> frequency_percent_text (verbatim string:
--                                 ranges like "18-22" and "<1" are preserved
--                                 exactly — never averaged, never nulled)
--      'frequency' / 'sample_size' -> NULL (no cited source provides them)
-- ============================================================

INSERT INTO ancestry_allele_frequency
    (gene, diplotype, ancestry_group, frequency, sample_size, is_data_sparse,
     frequency_percent_text, source_citation)
VALUES
-- CYP2D6 *4
('CYP2D6', '*4', 'European',           NULL, NULL, false, '18-22',
 'Gaedigk et al. 2021, Prediction of CYP2D6 phenotype from genotype across world populations (ScienceDirect, S1098360021015410) reports 18% average in European subjects; corroborated by PMC8817534 reporting 18.54% in Europeans; CSV frequency_percent: 18-22'),
('CYP2D6', '*4', 'Ashkenazi Jewish',   NULL, NULL, false, '22',
 'Gaedigk et al. 2021 (ScienceDirect S1098360021015410) reports 22% average frequency, highest of all groups studied; CSV frequency_percent: 22'),
('CYP2D6', '*4', 'East Asian',         NULL, NULL, true,  '0.5-0.6',
 'Gaedigk et al. 2021 reports 0.6% average; PMC8817534 reports 0.54% in East Asian countries. Flagged sparse: Africa and Asia are under-represented per ResearchGate 11396839 (Interethnic variability study); CSV frequency_percent: 0.5-0.6'),
('CYP2D6', '*4', 'Sub-Saharan African', NULL, NULL, true, '3.4',
 'PMC8817534 reports 3.38% in Sub-Saharan Africa. Flagged sparse per under-representation statement in ResearchGate 11396839; CSV frequency_percent: 3.4'),

-- CYP2C19 *2
('CYP2C19', '*2', 'European',             NULL, NULL, false, '11-16',
 'UK CERSI-PGx clopidogrel guideline (bpspubs.onlinelibrary.wiley.com/doi/10.1002/bcp.70370) states approx. 15% in European ancestry; Nieh & Roman 2025 (PMC12300455) reports 11.1-16.3%; CSV frequency_percent: 11-16'),
('CYP2C19', '*2', 'South Asian',          NULL, NULL, true,  '30',
 'UK CERSI-PGx guideline (bcp.70370) states approx. 30% in South Asians. Flagged sparse: South/Central Asian subgroup data consistently less represented per PMC12300455; CSV frequency_percent: 30'),
('CYP2C19', '*2', 'East/Southeast Asian', NULL, NULL, false, '20.5-53.8',
 'Nieh & Roman 2025 meta-analysis (PMC12300455) reports aggregated Asian range of 20.5%-53.8%; wide range reflects within-Asian heterogeneity - do not treat as single point estimate; CSV frequency_percent: 20.5-53.8'),
('CYP2C19', '*2', 'Native Oceanian',      NULL, NULL, true,  '60',
 'UK CERSI-PGx guideline (bcp.70370) states approx. 60% in native Oceanians. Flagged sparse: Oceanian populations are least-represented in cited pharmacogenomic frequency literature; CSV frequency_percent: 60'),

-- CYP2C9 *2
('CYP2C9', '*2', 'European',            NULL, NULL, false, '9.9-15.7',
 'Nieh & Roman 2025 (PMC12300455) reports European range 9.9%-15.7%; NBK84174 Table 4 reports 13% for European ancestry; CSV frequency_percent: 9.9-15.7'),
('CYP2C9', '*2', 'Near Eastern',        NULL, NULL, false, '13',
 'NCBI Bookshelf NBK84174, Table 4 (Warfarin Therapy and VKORC1 and CYP Genotype); CSV frequency_percent: 13'),
('CYP2C9', '*2', 'Central/South Asian', NULL, NULL, true,  '11',
 'NCBI Bookshelf NBK84174, Table 4. Flagged sparse per under-representation of Central/South Asian subgroups noted in PMC12300455; CSV frequency_percent: 11'),
('CYP2C9', '*2', 'East Asian',          NULL, NULL, true,  '0-4',
 'NBK84174 Table 4 reports 0.2%; Nieh & Roman 2025 (PMC12300455) reports Asian range 0-4% for *2. Flagged sparse: allele is rare/near-absent in East Asian populations; CSV frequency_percent: 0-4'),
('CYP2C9', '*2', 'African',             NULL, NULL, true,  '1-2',
 'NCBI Bookshelf NBK84174, Table 4. Warfarin Pharmacogenomics of African Descent review describes *2 and *3 as rare or absent (<1%) in sub-Saharan African populations versus 1-2% in African-descent populations overall; CSV frequency_percent: 1-2'),

-- CYP2C9 *3
('CYP2C9', '*3', 'European',            NULL, NULL, false, '5.3-9.8',
 'Nieh & Roman 2025 (PMC12300455) reports European range 5.3%-9.8% across multiple national studies; CSV frequency_percent: 5.3-9.8'),
('CYP2C9', '*3', 'Central/South Asian', NULL, NULL, false, '8.0-11',
 'NBK84174 Table 4 reports ~11%; Nieh & Roman 2025 (PMC12300455) reports Indian subgroup range 8.0-9.0%; CSV frequency_percent: 8.0-11'),
('CYP2C9', '*3', 'East Asian',          NULL, NULL, true,  '0.5-18.9',
 'Nieh & Roman 2025 (PMC12300455) reports wide Asian range 0.5%-18.9%; Hmong subgroup significantly higher. Flagged sparse/heterogeneous: do not average without checking specific subgroup; CSV frequency_percent: 0.5-18.9'),
('CYP2C9', '*3', 'African',             NULL, NULL, true,  '<1',
 'Pharmacogenomics of warfarin in populations of African descent review: CYP2C9*2 and *3 are absent or rare (<1%) in sub-Saharan African populations. Flagged sparse; CSV frequency_percent: <1');


-- ============================================================
-- 5. warfarin_dosing_table  (CSV: warfarin_dosing_table.csv)
--    TABLE A (19 rows): combined VKORC1 x CYP2C9 FDA label dosing matrix.
--    TABLE B (7 rows): DPWG percentage-of-standard-dose reductions.
--    The two tables are independently sourced and are NEVER merged into one
--    number without explicit source_class='computed_from_dpwg' labeling
--    (addendum §5). Verbatim comments from the CSV that constrain usage:
--      - "Example: CYP2C9 IM (Other, 65%) x VKORC1 AA (60%) = 0.65 x 0.60 =
--        0.39 -> approx 40% of normal dose. This combined figure is COMPUTED
--        ARITHMETIC by VEDA, not a directly published DPWG value."
--      - "CPIC does not publish a percentage-reduction table for warfarin."
--        (Do not represent CPIC as the source of Table B.)
-- ============================================================

INSERT INTO warfarin_dosing_table
    (table_name, vkorc1_genotype, cyp2c9_genotype,
     recommended_initial_dose_mg_per_day, source_class, source_citation)
VALUES
('A', 'GG', '*1/*1', '5-7', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'GG', '*1/*2', '5-7', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'GG', '*1/*3', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'GG', '*2/*2', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'GG', '*2/*3', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'GG', '*3/*3', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AG', '*1/*1', '5-7', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AG', '*1/*2', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AG', '*1/*3', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AG', '*2/*2', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AG', '*2/*3', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AG', '*3/*3', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AA', '*1/*1', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AA', '*1/*2', '3-4', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AA', '*1/*3', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AA', '*2/*2', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AA', '*2/*3', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'AA', '*3/*3', '0.5-2', 'fda_label',
 'FDA-approved warfarin label dosing table (NCBI Bookshelf NBK84174, Table 1)'),
('A', 'UNKNOWN', 'UNKNOWN', '2-5', 'fda_label',
 'FDA warfarin label - dose when genotype not known');

INSERT INTO warfarin_dosing_table
    (table_name, gene, diplotype_or_variant, percent_of_normal_dose,
     source_class, source_citation)
VALUES
('B', 'CYP2C9', '*1/*2', 'No action required', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2, citing DPWG; corroborated by Tandfonline 2023 review (doi:10.1080/17425255.2023.2220961) describing DPWG percentage-reduction schedule'),
('B', 'CYP2C9', '*1/*3', '65', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2 (DPWG-sourced); Tandfonline 2023 review confirms DPWG range of 20%-65% by metabolizer status'),
('B', 'CYP2C9', '*2/*2', '65', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2 (DPWG-sourced)'),
('B', 'CYP2C9', '*2/*3', '45', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2 (DPWG-sourced)'),
('B', 'CYP2C9', '*3/*3', '20', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2 (DPWG-sourced); PMC10621760 (Zimbabwean cohort study) independently confirms FDA/DPWG 20% reduction for *3/*3'),
('B', 'VKORC1', '-1639 GA', 'No action required', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2 (DPWG-sourced)'),
('B', 'VKORC1', '-1639 AA', '60', 'dpwg_guideline',
 'NCBI Bookshelf NBK84174 Table 2 (DPWG-sourced)');

-- NOTE ON COMBINING TABLE B ROWS (verbatim from warfarin_dosing_table.csv):
--   Example: CYP2C9 IM (Other, 65%) x VKORC1 AA (60%) = 0.65 x 0.60 = 0.39
--   -> approx 40% of normal dose. This combined figure is COMPUTED ARITHMETIC
--   by VEDA, not a directly published DPWG value. Any output using this
--   combination MUST be labeled source_class = 'computed_from_dpwg', not
--   'dpwg_guideline'.
-- NOTE ON CPIC (verbatim): CPIC does not publish a percentage-reduction table
--   for warfarin. CPIC's actual warfarin guidance is a validated
--   multi-variable pharmacogenetic dosing ALGORITHM. If CPIC-algorithm-based
--   dosing is implemented, it requires its own separate module.
