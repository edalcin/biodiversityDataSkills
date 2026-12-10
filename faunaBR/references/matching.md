# How `fauna_br.py` matches a name

The script fetches every record of the genus in one call and compares locally;
the same rows serve matching, homonyms and suggestions.

## 1. Parse

- `%`, `_`, `*`, `"` and `/` removed; whitespace collapsed; genus capitalised.
- **Subgenus**: one word in parentheses after the genus — `Aedes (Stegomyia)
  aegypti`. A parenthesis holding a comma or year is authorship.
- **Epithets**: lower-case words; `ONCA` and `Onca (Linnaeus, 1758)` are
  accepted too. `Panthera Oken` is read as genus + author; if no such author
  exists, it is retried as a binomial.
- **Trinomials** need no marker; `subsp.`/`ssp.`/`var.`/`f.` are dropped.
- **Open nomenclature**: `cf.`, `aff.`, `nr.`, `gr.` are dropped; `sp.`/`spp.`
  cut the name at the genus. Warning `open_nomenclature`: the result is about
  the name, not a confirmation of the identification.

## 2. Compare

Genus, epithet and infraspecific epithet must be equal, ignoring accents and
ligatures. The **subgenus is not compared**: under the ICZN (Art. 6.1) an
interpolated subgenus does not count as part of the binomen, so `Aedes aegypti`
matches `Aedes (Stegomyia) aegypti`, with warning `subgenus_differs`.

## 3. Homonyms

Several records share the name: authorship narrows them first (parentheses,
`&`/`et`, initials and accents ignored; different years never match), then the
subgenus. Authorship that matches none gives `author_mismatch`.

If those left lead to one accepted name -> `exact` + `homonyms_converge`.
Otherwise -> `ambiguous` with every candidate. The script never picks one
because it is accepted (*Simulium lutzianum* Pinto is accepted; *S. lutzianum*
(Enderlein) is a synonym of *S. pertinax*).

## 4. Synonyms

The accepted name is followed through other synonyms, at most 5 steps:

- one accepted name -> `exact`, `synonym`; `synonym_chain` when more than one
  step was needed;
- several accepted names -> `ambiguous` + `multiple_accepted`
  (*Cynomops paranus*);
- none -> `exact`, `synonym` + `accepted_unresolved`, no data.

## 5. Nothing matched

`difflib` ratio >= 0.85 against the species of the genus, or of genera spelt
like it -> `suggestion` (up to 3), else `not_found`. The catalogue often lacks
original combinations, so a valid species may be `not_found` under an old genus.

## 6. One-word input

Any rank above species: genus, family, order, class… Same rules for homonyms
(162 genus names repeat). `Genus (Subgenus)` looks up the subgenus.

Unlike `flora-funga-br`, there is no `outside_checklist` (the service exposes
no name outside the checklist), no `unresolved` status and no hybrid handling.
