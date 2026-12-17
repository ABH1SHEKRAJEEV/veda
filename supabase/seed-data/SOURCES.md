# SOURCES.md — Bibliography for VEDA Seed Data

Every value in the four CSVs traces to one of these sources. Verify independently before your team trusts any row in a demo — this is a starting point, not a substitute for your own check.

## CYP2D6 + Codeine

- **CPIC 2021 Update: Crews KR et al.** "Clinical Pharmacogenetics Implementation Consortium Guideline for CYP2D6, OPRM1, and COMT Genotypes and Select Opioid Therapy." *Clin Pharmacol Ther.* 2021.
  Full text/tables: https://files.cpicpgx.org/data/guideline/publication/opioids/2020/33387367.pdf
- **NCBI Bookshelf summary (plain-language, same data):** "Codeine Therapy and CYP2D6 Genotype." Medical Genetics Summaries.
  https://www.ncbi.nlm.nih.gov/books/NBK100662/

## CYP2C19 + Clopidogrel

- **CPIC 2022 Update: Lee CR et al.** "Clinical Pharmacogenetics Implementation Consortium Guideline for CYP2C19 Genotype and Clopidogrel Therapy: 2022 Update." *Clin Pharmacol Ther.* 2022. doi:10.1002/cpt.2526
- **NCBI Bookshelf summary:** "Clopidogrel Therapy and CYP2C19 Genotype." Medical Genetics Summaries.
  https://www.ncbi.nlm.nih.gov/books/NBK84114/
- **Full text / tables:** https://pmc.ncbi.nlm.nih.gov/articles/PMC9287492/ (PMC9287492; PMID 35034351) — Tables 1, 2 and 3 are the authoritative source for the CYP2C19 phenotype mapping and for every clopidogrel recommendation row, including the neurovascular (Table 3) indications.
- **Corrected citation:** an earlier revision of this project cited **PMC10365887**, which is *not* the CPIC 2022 update — it is a 2023 Maastricht Consensus Conference position paper on thrombosis. It does discuss CYP2C19-guided P2Y12 therapy but contains no CPIC phenotype/diplotype/recommendation table, so it could not support any seed row. All CYP2C19 citations now point at PMC9287492.
- **UK CERSI-PGx clopidogrel guideline** (2025) — additional context on population allele frequency by ancestry.
  https://bpspubs.onlinelibrary.wiley.com/doi/10.1002/bcp.70370

## CYP2C9 + VKORC1 + Warfarin

- **FDA-approved warfarin label dosing table**, reproduced with full citation trail in: "Warfarin Therapy and VKORC1 and CYP Genotype." NCBI Bookshelf Medical Genetics Summaries.
  https://www.ncbi.nlm.nih.gov/books/NBK84174/
- **Underlying CPIC guideline:** Johnson JA et al. "Clinical Pharmacogenetics Implementation Consortium Guidelines for CYP2C9 and VKORC1 Genotypes and Warfarin Dosing."

## Enzyme Interaction Strengths (Flockhart Table-derived)

- **Primary reference table (not directly fetched, cited via secondary sources below):** Flockhart DA. "Cytochrome P450 Drug Interaction Table." Indiana University School of Medicine. https://drug-interactions.medicine.iu.edu — **your team should cross-check the enzyme_interactions.csv rows directly against this live table before finalizing**, since it is periodically updated and is the authoritative source.
- **Secondary sources citing Flockhart classifications used to build this CSV:**
  - Nature Scientific Reports 2025 (PMC12246248) — CYP2D6 inhibitor classification used for a register-based study.
  - FDA "Drug Development and Drug Interactions: Table of Substrates, Inhibitors and Inducers." https://www.fda.gov/drugs/drug-interactions-labeling/drug-development-and-drug-interactions-table-substrates-inhibitors-and-inducers
  - Clinical trial protocol appendices (NCT03008187, NCT04886518) listing strong/moderate CYP2D6 inhibitors — these are regulatory-filed documents, used here only as corroboration, not primary source.
- **Omeprazole/esomeprazole + CYP2C19:** FDA-approved clopidogrel label, Boxed Warning and Sections 5.1/7.1.
  https://www.accessdata.fda.gov/spl/data/eabdb8dc-24aa-4457-b0ec-5e152a1046b9/eabdb8dc-24aa-4457-b0ec-5e152a1046b9.xml

## Ancestry Allele Frequencies

- **CYP2D6*4 by ancestry:** Gaedigk A et al. "Prediction of CYP2D6 phenotype from genotype across world populations." *Genet Med.* 2021.
  https://www.sciencedirect.com/science/article/pii/S1098360021015410
  Cross-checked against: "Frequencies of CYP2D6 genetic polymorphisms in Arab populations," *Hum Genomics.* 2022. https://link.springer.com/article/10.1186/s40246-022-00378-z
- **CYP2C19*2 by ancestry:** UK CERSI-PGx clopidogrel guideline (bcp.70370, above), and Nieh HE, Roman YM. "Major Allele Frequencies in CYP2C9 and CYP2C19 in Asian and European Populations." *J Pers Med.* 2025. doi:10.3390/jpm15070274. https://pmc.ncbi.nlm.nih.gov/articles/PMC12300455
- **CYP2C9*2/*3 by ancestry:** NCBI Bookshelf NBK84174 (Table 4, above); Nieh & Roman 2025 (above); Perera MA. "Pharmacogenomics of warfarin in populations of African descent." *Br J Clin Pharmacol.* 2012. https://bpspubs.onlinelibrary.wiley.com/doi/10.1111/j.1365-2125.2012.04354.x

## Known Gaps — Do Not Fill These In Without Sourcing Them Yourself

- **Exact gnomAD sample sizes and point-estimate frequencies per specific variant** were not retrieved — the CSVs use published literature-review ranges instead, which is a legitimate and arguably more transparent approach, but if your `ACCEPTANCE_CRITERIA.md` or judges specifically expect gnomAD-sourced numbers, pull those directly from https://gnomad.broadinstitute.org by searching each defining variant's rsID.
- **Terbinafine's CYP2D6 inhibitor strength is inconsistent across sources** (strong in one clinical trial protocol, moderate in another Flockhart-derived citation) — flagged explicitly in `enzyme_interactions.csv`. Confirm against the live Flockhart table before using in a demo.
- **CYP2C19*2 frequency in the broad "East/Southeast Asian" category spans a very wide range (20.5%-53.8%)** across subgroups — this is a real documented heterogeneity, not an error, but don't collapse it into one number for a demo without picking a specific subgroup and citing it.
