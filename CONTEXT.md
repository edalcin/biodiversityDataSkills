# biodiversityDataSkills

Agent skills for biodiversity data work: standards (Darwin Core, SKOS, PROV), nomenclature (ICZN) and name services such as the Flora e Funga do Brasil checklist.

## Language

### Flora e Funga do Brasil names

**Flora e Funga do Brasil**:
The official checklist of plants, algae and fungi of Brazil kept by the Jardim Botânico do Rio de Janeiro; the authority the `floraFungaBR` skill validates names against.
_Avoid_: Flora do Brasil 2020, Reflora (Reflora is the wider system that hosts it)

**Checklist**:
The set of names curated in **Flora e Funga do Brasil** and carrying a **Taxonomic status**; a name can be known to the wider name system without being in the **Checklist**.
_Avoid_: Lista, database

**Canonical name**:
A scientific name reduced to genus, epithet(s) and rank marker, without **Authorship**.
_Avoid_: Clean name, bare name

**Authorship**:
The author citation that follows a **Canonical name** (e.g. "(Nees & Mart.) Barroso").
_Avoid_: Author string, autor

**Homonym**:
One of several **Checklist** records that share the same **Canonical name** but differ in **Authorship**.

**Hybrid spelling variant**:
A **Checklist** record of the same name written with and without the hybrid sign `×` (e.g. *Citrus ×sinensis* and *Citrus sinensis*), often with the same **Authorship** but a different **Taxonomic status**; treated like a **Homonym** when deciding the **Match type**.
_Avoid_: Hybrid homonym, duplicate

**Match type**:
How an input name was found: `exact` (one record, or **Homonyms** that all lead to the same accepted name), `ambiguous` (**Homonyms** leading to different accepted names), `outside_checklist` (known to the name system but not in the **Checklist**), `suggestion` (only close spellings found) or `not_found`.
_Avoid_: Match status, result

**Taxonomic status**:
Whether a **Checklist** name is `accepted`, a `synonym` of an accepted name, or `unresolved` (no status assigned, e.g. names of uncertain application).
_Avoid_: Name status, validity

**Suggestion**:
A close-spelling **Checklist** name offered for an input that matched nothing; never applied without the user's confirmation.
_Avoid_: Auto-correction, fuzzy match

### Fauna do Brasil names

**Fauna do Brasil**:
The Catálogo Taxonômico da Fauna do Brasil, the official checklist of the animals of Brazil; the authority the `faunaBR` skill validates names against. **Homonym**, **Match type**, **Taxonomic status** and **Suggestion** apply to it as they do to **Flora e Funga do Brasil**.
_Avoid_: CTFB in prose, lista da fauna

**Interpolated subgenus**:
A subgenus written in parentheses between genus and epithet (e.g. *Aedes (Stegomyia) aegypti*); it is not part of the name being matched.

**Synonym chain**:
A synonym whose accepted name is reached only through other synonyms.

**Multiple accepted names**:
A synonym that leads to more than one accepted name; its **Match type** is `ambiguous`.
