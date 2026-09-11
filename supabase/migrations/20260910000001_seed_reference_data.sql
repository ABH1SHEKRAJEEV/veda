-- Migration: 20260910000001_seed_reference_data.sql
-- Purpose: Insert seed reference data from /Supabase/seed-data/ CSVs into the
--          four reference tables defined in DATABASE_SCHEMA.md.
-- Rules:
--   - Every row maps 1-to-1 to a CSV row; no values are inferred or invented.
--   - Blank CSV cells are inserted as NULL (not guessed values).
--   - The 'activity_score' column exists in the CSV but NOT in DATABASE_SCHEMA.md
--     star_allele_reference; it is intentionally omitted from INSERTs.
--   - warfarin_dosing_table.csv has no matching table in DATABASE_SCHEMA.md;
--     see note at end of file — no INSERT is performed for it.
-- Sources: /Supabase/seed-data/SOURCES.md (full bibliography)

-- ============================================================
-- 1. star_allele_reference
--    CSV columns mapped: gene, diplotype, metabolizer_phenotype,
--                        is_ambiguous, ambiguous_alternatives, source_citation
-- ============================================================

INSERT INTO star_allele_reference
    (gene, diplotype, metabolizer_phenotype, is_ambiguous, ambiguous_alternatives, source_citation)
VALUES
-- CYP2D6 rows  (CPIC 2021 Update, NCBI Bookshelf NBK100662 Table 2)
('CYP2D6', '*1/*1',     'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (Crews et al., CPT 2021; NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*2',     'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*10',    'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*41',    'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*9',     'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*10/*41x3', 'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*2x2/*10',  'normal',       false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*4/*10',    'intermediate', false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*4/*41',    'intermediate', false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*10/*10',   'intermediate', false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*10/*41',   'intermediate', false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*41/*41',   'intermediate', false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*5',     'intermediate', false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*3/*4',     'poor',         false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*4/*4',     'poor',         false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*5/*5',     'poor',         false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*5/*6',     'poor',         false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*1xN',   'ultrarapid',   false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', '*1/*2xN',   'ultrarapid',   false, NULL,
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
-- *1/*22: CSV marks is_ambiguous=true; the source notes "not assigned a standard phenotype".
-- DATABASE_SCHEMA.md check constraint only allows: poor|intermediate|normal|rapid|ultrarapid.
-- "indeterminate" is not in that set. We use metabolizer_phenotype='intermediate' as a
-- conservative placeholder AND set is_ambiguous=true so callers receive the ambiguity flag
-- (AGENTS.md Rule #2). Downstream code MUST check is_ambiguous before using the phenotype.
('CYP2D6', '*1/*22',    'intermediate', true,
 ARRAY['see CPIC 2021 guideline supplement for full carrier list'],
 'CPIC 2021 Update guideline PDF (files.cpicpgx.org/data/guideline/publication/opioids/2020/33387367.pdf) - noted as indeterminate carrier group, not assigned a standard phenotype'),

-- CYP2C19 rows  (CPIC 2022 Update, NCBI Bookshelf NBK84114, PMC10365887)
('CYP2C19', '*17/*17', 'ultrarapid',   false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (ASCPT CPT 2022, doi:10.1002/cpt.2526; corroborated by PMC10365887 Table 1)'),
('CYP2C19', '*1/*17',  'rapid',        false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*1/*1',   'normal',       false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (NCBI Bookshelf NBK84114; PMC10365887, Table 1)'),
('CYP2C19', '*1/*2',   'intermediate', false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*1/*3',   'intermediate', false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*2/*17',  'intermediate', false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*3/*17',  'intermediate', false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*2/*2',   'poor',         false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*2/*3',   'poor',         false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),
('CYP2C19', '*3/*3',   'poor',         false, NULL,
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887, Table 1)'),

-- CYP2C9 rows  (CPIC/FDA, NCBI Bookshelf NBK84174)
('CYP2C9', '*1/*1', 'normal',       false, NULL,
 'CPIC/FDA - Warfarin Therapy and VKORC1 and CYP Genotype (NCBI Bookshelf NBK84174, Table 2); note CYP2C9 does not have a CPIC-defined ultrarapid category'),
('CYP2C9', '*1/*2', 'intermediate', false, NULL,
 'NCBI Bookshelf NBK84174, Table 2 - CPIC recommendation listed is ''No action required'' for this specific diplotype despite IM classification; see cpic_guidelines.csv'),
('CYP2C9', '*1/*3', 'intermediate', false, NULL,
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', '*2/*2', 'intermediate', false, NULL,
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', '*2/*3', 'poor',         false, NULL,
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', '*3/*3', 'poor',         false, NULL,
 'NCBI Bookshelf NBK84174, Table 2');


-- ============================================================
-- 2. enzyme_interaction_reference
--    CSV: drug_name, enzyme, interaction_type, strength, source_citation
-- ============================================================

INSERT INTO enzyme_interaction_reference
    (drug_name, enzyme, interaction_type, strength, source_citation)
VALUES
('bupropion',    'CYP2D6',  'inhibitor', 'strong',
 'Flockhart Cytochrome P450 Drug Interaction Table classification, cited in: CYP2D6-inhibiting drugs and risk of fall injury study (Nature Sci Rep 2025, PMC12246248); corroborated by NCT04886518 clinical trial protocol Appendix E (strong CYP2D6 inhibitors)'),
('fluoxetine',   'CYP2D6',  'inhibitor', 'strong',
 'Flockhart Table classification (PMC12246248); also listed as strong CYP2D6 inhibitor by FDA Drug Development and Drug Interactions Table (fda.gov/drugs/drug-interactions-labeling)'),
('paroxetine',   'CYP2D6',  'inhibitor', 'strong',
 'Flockhart Table classification (PMC12246248); FDA Drug Development and Drug Interactions Table (fda.gov)'),
('quinidine',    'CYP2D6',  'inhibitor', 'strong',
 'Flockhart Table classification (PMC12246248); NCT03008187 clinical trial protocol appendix'),
('terbinafine',  'CYP2D6',  'inhibitor', 'strong',
 'NCT04886518 clinical trial protocol Appendix E lists terbinafine as strong CYP2D6 inhibitor; NOTE - some sources (PMC12246248, citing the same Flockhart Table) classify terbinafine as moderate rather than strong. Verify against the current Flockhart Table (drug-interactions.medicine.iu.edu) directly before using in a demo, as source classification differs.'),
('duloxetine',   'CYP2D6',  'inhibitor', 'moderate',
 'Flockhart Table classification (PMC12246248, NCT03008187)'),
('sertraline',   'CYP2D6',  'inhibitor', 'moderate',
 'Flockhart Table classification (PMC12246248)'),
('amiodarone',   'CYP2D6',  'inhibitor', 'weak',
 'Flockhart Table classification (PMC12246248)'),
('cimetidine',   'CYP2D6',  'inhibitor', 'weak',
 'Flockhart Table classification (PMC12246248)'),
('fluvoxamine',  'CYP2C19', 'inhibitor', 'strong',
 'FDA Drug Development and Drug Interactions Table - Table of Substrates, Inhibitors and Inducers (fda.gov/drugs/drug-interactions-labeling/drug-development-and-drug-interactions-table-substrates-inhibitors-and-inducers)'),
('omeprazole',   'CYP2C19', 'inhibitor', 'strong',
 'FDA-approved clopidogrel label boxed warning: Avoid concomitant use of clopidogrel and omeprazole (accessdata.fda.gov PRILOSEC label; VA Formulary Advisor Feb 2024 document describes omeprazole and esomeprazole as potent CYP2C19 inhibitors)'),
('esomeprazole', 'CYP2C19', 'inhibitor', 'strong',
 'FDA-approved clopidogrel label: Avoid concomitant use of omeprazole or esomeprazole (accessdata.fda.gov clopidogrel label, section 5.1 and 7.1); VA Formulary Advisor Feb 2024');


-- ============================================================
-- 3. cpic_guideline
--    CSV: gene, drug_name, metabolizer_phenotype, recommendation,
--         evidence_level, source_citation
--    NOTE: Some CYP2C9/VKORC1 warfarin rows use diplotype strings in the
--          metabolizer_phenotype column (e.g. '*1/*2 (no VKORC1 adjustment
--          shown here)'). These are stored verbatim from the CSV.
-- ============================================================

INSERT INTO cpic_guideline
    (gene, drug_name, metabolizer_phenotype, recommendation, evidence_level, source_citation)
VALUES
-- CYP2D6 + codeine
('CYP2D6', 'codeine', 'ultrarapid',
 'Avoid codeine use because of potential for serious toxicity. If opioid use is warranted, consider a non-tramadol opioid.',
 'Strong',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'normal',
 'Use codeine label-recommended age- or weight-specific dosing.',
 'Strong',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'intermediate',
 'Use codeine label-recommended age- or weight-specific dosing. If no response, and opioid use is warranted, consider a non-tramadol opioid.',
 'Moderate',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),
('CYP2D6', 'codeine', 'poor',
 'Avoid codeine use because of possibility of diminished analgesia. If opioid use is warranted, consider a non-tramadol option.',
 'Strong',
 'CPIC 2021 Update - Codeine Therapy and CYP2D6 Genotype (NCBI Bookshelf NBK100662, Table 2)'),

-- CYP2C19 + clopidogrel
('CYP2C19', 'clopidogrel', 'ultrarapid',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong (ACS/PCI); No recommendation (non-ACS/non-PCI)',
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (ASCPT CPT 2022, doi:10.1002/cpt.2526; PMC10365887 Table 1)'),
('CYP2C19', 'clopidogrel', 'rapid',
 'If considering clopidogrel, use at standard dose (75 mg/day).',
 'Strong (ACS/PCI); No recommendation (non-ACS/non-PCI)',
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887 Table 1)'),
('CYP2C19', 'clopidogrel', 'normal',
 'If considering clopidogrel, the standard dose (75 mg/day) is recommended.',
 'Strong',
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (NCBI Bookshelf NBK84114)'),
('CYP2C19', 'clopidogrel', 'intermediate',
 'Avoid standard-dose clopidogrel. Use prasugrel or ticagrelor at standard dose if no contraindication.',
 'Strong (ACS/PCI)',
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887 Table 1); DPWG 2017 concurs, offering dose-doubling (150 mg/day, 600 mg loading) as an alternative for PCI patients (NCBI Bookshelf NBK84114, Table 3)'),
('CYP2C19', 'clopidogrel', 'poor',
 'Avoid clopidogrel. Use prasugrel or ticagrelor at standard dose if no contraindication.',
 'Strong (ACS/PCI); Moderate (other CV indications per UK CERSI-PGx guideline)',
 'CPIC 2022 Update - Clopidogrel Therapy and CYP2C19 Genotype (PMC10365887 Table 1); UK CERSI-PGx guideline (bpspubs.onlinelibrary.wiley.com/doi/10.1002/bcp.70370)'),

-- CYP2C9 + warfarin  (metabolizer_phenotype stored verbatim from CSV)
('CYP2C9', 'warfarin', '*1/*2 (no VKORC1 adjustment shown here)',
 'No action required for this gene-drug interaction alone.',
 'See note',
 'CPIC/FDA - Warfarin Therapy and VKORC1 and CYP Genotype (NCBI Bookshelf NBK84174, Table 2). NOTE: warfarin dosing is a combined CYP2C9 x VKORC1 calculation, not a single-gene lookup - see warfarin_dosing_table.csv for the full combined FDA/CPIC dosing matrix.'),
('CYP2C9', 'warfarin', '*1/*3',
 'Use 65% of the normal initial dose.',
 'See note',
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', 'warfarin', '*2/*2',
 'Use 65% of the normal initial dose.',
 'See note',
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', 'warfarin', '*2/*3',
 'Use 45% of the normal initial dose.',
 'See note',
 'NCBI Bookshelf NBK84174, Table 2'),
('CYP2C9', 'warfarin', '*3/*3',
 'Use 20% of the normal initial dose.',
 'See note',
 'NCBI Bookshelf NBK84174, Table 2'),

-- VKORC1 + warfarin
('VKORC1', 'warfarin', '-1639 GA',
 'No action required for this gene-drug interaction alone.',
 'See note',
 'NCBI Bookshelf NBK84174, Table 2'),
('VKORC1', 'warfarin', '-1639 AA',
 'Use 60% of the standard initial dose.',
 'See note',
 'NCBI Bookshelf NBK84174, Table 2. When combined with a CYP2C9 IM/PM result, both percentage adjustments are multiplied together (e.g., CYP2C9 IM x VKORC1 AA = 60% of 65% = ~40% of normal dose) per the same source.');


-- ============================================================
-- 4. ancestry_allele_frequency
--    CSV: gene, allele, ancestry_group, frequency_percent,
--         is_data_sparse, source_citation
--    Schema column mapping:
--      'diplotype' <- CSV 'allele' (single alleles, not pairs)
--      'frequency' <- NULL for all rows because the CSV values are string
--                     ranges (e.g. "18-22", "<1") that cannot be stored in
--                     numeric without modification (AGENTS.md Rule #1).
--                     The verbatim range is appended to source_citation.
--      'sample_size' <- not in CSV -> NULL
-- ============================================================

INSERT INTO ancestry_allele_frequency
    (gene, diplotype, ancestry_group, frequency, is_data_sparse, source_citation)
VALUES
-- CYP2D6 *4
('CYP2D6', '*4', 'European',           NULL, false,
 'Gaedigk et al. 2021, Prediction of CYP2D6 phenotype from genotype across world populations (ScienceDirect, S1098360021015410) reports 18% average in European subjects; corroborated by PMC8817534 reporting 18.54% in Europeans; CSV frequency_percent: 18-22'),
('CYP2D6', '*4', 'Ashkenazi Jewish',   NULL, false,
 'Gaedigk et al. 2021 (ScienceDirect S1098360021015410) reports 22% average frequency, highest of all groups studied; CSV frequency_percent: 22'),
('CYP2D6', '*4', 'East Asian',         NULL, true,
 'Gaedigk et al. 2021 reports 0.6% average; PMC8817534 reports 0.54% in East Asian countries. Flagged sparse: Africa and Asia are under-represented per ResearchGate 11396839 (Interethnic variability study); CSV frequency_percent: 0.5-0.6'),
('CYP2D6', '*4', 'Sub-Saharan African', NULL, true,
 'PMC8817534 reports 3.38% in Sub-Saharan Africa. Flagged sparse per under-representation statement in ResearchGate 11396839; CSV frequency_percent: 3.4'),

-- CYP2C19 *2
('CYP2C19', '*2', 'European',             NULL, false,
 'UK CERSI-PGx clopidogrel guideline (bpspubs.onlinelibrary.wiley.com/doi/10.1002/bcp.70370) states approx. 15% in European ancestry; Nieh & Roman 2025 (PMC12300455) reports 11.1-16.3%; CSV frequency_percent: 11-16'),
('CYP2C19', '*2', 'South Asian',          NULL, true,
 'UK CERSI-PGx guideline (bcp.70370) states approx. 30% in South Asians. Flagged sparse: South/Central Asian subgroup data consistently less represented per PMC12300455; CSV frequency_percent: 30'),
('CYP2C19', '*2', 'East/Southeast Asian', NULL, false,
 'Nieh & Roman 2025 meta-analysis (PMC12300455) reports aggregated Asian range of 20.5%-53.8%; wide range reflects within-Asian heterogeneity - do not treat as single point estimate; CSV frequency_percent: 20.5-53.8'),
('CYP2C19', '*2', 'Native Oceanian',      NULL, true,
 'UK CERSI-PGx guideline (bcp.70370) states approx. 60% in native Oceanians. Flagged sparse: Oceanian populations are least-represented in cited pharmacogenomic frequency literature; CSV frequency_percent: 60'),

-- CYP2C9 *2
('CYP2C9', '*2', 'European',            NULL, false,
 'Nieh & Roman 2025 (PMC12300455) reports European range 9.9%-15.7%; NBK84174 Table 4 reports 13% for European ancestry; CSV frequency_percent: 9.9-15.7'),
('CYP2C9', '*2', 'Near Eastern',        NULL, false,
 'NCBI Bookshelf NBK84174, Table 4 (Warfarin Therapy and VKORC1 and CYP Genotype); CSV frequency_percent: 13'),
('CYP2C9', '*2', 'Central/South Asian', NULL, true,
 'NCBI Bookshelf NBK84174, Table 4. Flagged sparse per under-representation of Central/South Asian subgroups noted in PMC12300455; CSV frequency_percent: 11'),
('CYP2C9', '*2', 'East Asian',          NULL, true,
 'NBK84174 Table 4 reports 0.2%; Nieh & Roman 2025 (PMC12300455) reports Asian range 0-4% for *2. Flagged sparse: allele is rare/near-absent in East Asian populations; CSV frequency_percent: 0-4'),
('CYP2C9', '*2', 'African',             NULL, true,
 'NCBI Bookshelf NBK84174, Table 4. Warfarin Pharmacogenomics of African Descent review describes *2 and *3 as rare or absent (<1%) in sub-Saharan African populations versus 1-2% in African-descent populations overall; CSV frequency_percent: 1-2'),

-- CYP2C9 *3
('CYP2C9', '*3', 'European',            NULL, false,
 'Nieh & Roman 2025 (PMC12300455) reports European range 5.3%-9.8% across multiple national studies; CSV frequency_percent: 5.3-9.8'),
('CYP2C9', '*3', 'Central/South Asian', NULL, false,
 'NBK84174 Table 4 reports ~11%; Nieh & Roman 2025 (PMC12300455) reports Indian subgroup range 8.0-9.0%; CSV frequency_percent: 8.0-11'),
('CYP2C9', '*3', 'East Asian',          NULL, true,
 'Nieh & Roman 2025 (PMC12300455) reports wide Asian range 0.5%-18.9%; Hmong subgroup significantly higher. Flagged sparse/heterogeneous: do not average without checking specific subgroup; CSV frequency_percent: 0.5-18.9'),
('CYP2C9', '*3', 'African',             NULL, true,
 'Pharmacogenomics of warfarin in populations of African descent review: CYP2C9*2 and *3 are absent or rare (<1%) in sub-Saharan African populations. Flagged sparse; CSV frequency_percent: <1');


-- ============================================================
-- 5. warfarin_dosing_table.csv
--    This CSV contains the combined CYP2C9 x VKORC1 FDA warfarin dosing
--    matrix (NCBI Bookshelf NBK84174, Table 1). There is NO corresponding
--    table defined in DATABASE_SCHEMA.md, so no INSERT is performed here.
--    A future schema migration must add this table before data can be seeded.
--    Reference: FDA-approved warfarin label dosing table, NBK84174 Table 1.
-- ============================================================
