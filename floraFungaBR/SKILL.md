---
name: flora-funga-br
description: >
  Flora e Funga do Brasil — validates plant, alga and fungus names against the
  official Brazilian checklist (JBRJ web service servicos.jbrj.gov.br/v2/flora),
  tells accepted names from synonyms and follows a synonym to its accepted name,
  suggests close spellings, and fetches the associated data: distribution by
  state, endemism, phytogeographic domains (Amazônia, Cerrado, Mata Atlântica,
  Caatinga, Pampa, Pantanal), life form, habitat, vegetation type, vernacular
  names, synonym relationships and vouchers. Also lists the species of a family
  or genus with filters (state, domain, endemic, life form) and validates whole
  CSV/XLSX name lists. Use whenever the user mentions "Flora e Funga do Brasil",
  "Flora do Brasil", "Reflora", "Lista de Espécies da Flora do Brasil", asks
  whether a plant or fungus name is accepted, valid, correct or a synonym, asks
  where a Brazilian plant/fungus occurs or whether it is endemic, asks which
  species of a family/genus occur in a state or biome, or wants a spreadsheet of
  botanical/mycological names checked — even without naming the service.
license: MIT
compatibility: Python 3.9+ (standard library only; openpyxl optional for .xlsx); network access to servicos.jbrj.gov.br
metadata:
  author: biodiversityDataSkills
  repository: https://github.com/edalcin/biodiversityDataSkills
  source: https://servicos.jbrj.gov.br/v2/flora/
---

# Flora e Funga do Brasil

The **Flora e Funga do Brasil** is the official checklist of the plants, algae
and fungi of Brazil, kept by the Jardim Botânico do Rio de Janeiro (JBRJ). This
skill answers through its public web service only — every fact comes from a
live call made by `scripts/flora_br.py`. Answer from the script's output, never
from memory: names, statuses and distributions change with each revision.

Scope: plants, algae and fungi of Brazil. Animals belong to the
`fauna-br` skill (and zoological nomenclature to `iczn`). The service holds no threat
status (CNCFlora) and no herbarium lookup; say so when asked.

## Steps

1. **Pick the subcommand** from the question:

   | Question | Command |
   |---|---|
   | one name: is it accepted? synonym of what? where does it occur? | `python floraFungaBR/scripts/flora_br.py name "<name>"` |
   | a list or spreadsheet of names | `python floraFungaBR/scripts/flora_br.py validate <file> [--full]` |
   | species of a family, optionally filtered | `python floraFungaBR/scripts/flora_br.py family <Family> [filters]` |
   | species of a genus, optionally filtered | `python floraFungaBR/scripts/flora_br.py genus <Genus> [--family F] [filters]` |

   Filters: `--uf PR`, `--domain "Mata Atlântica"`, `--endemic`,
   `--life-form Árvore`, `--status accepted|synonym|unresolved|all` (default
   `accepted`). Pass the name exactly as the user wrote it: the script
   normalises spacing, case, hybrid sign and rank markers itself.

2. **Run it** and read the JSON on stdout. Exit codes: `0` done (a `not_found`
   is a result), `1` web service unreachable after retries — tell the user the
   JBRJ service is down and to retry later, `2` usage/input error — the message
   on stderr says what to fix (column not found, `openpyxl` missing, or more
   than 300 species to fetch: ask the user before re-running with `--yes`, the
   message gives the time estimate).

3. **Answer** in the user's language, led by `matchType` and `taxonomicStatus`
   (meanings and wording: [`references/output.md`](references/output.md)):
   - `exact` + `accepted`: the name is accepted; give the full name with
     authorship and the family.
   - `exact` + `synonym`: name the accepted name (`accepted.scientificname`);
     associated data then describes the accepted name (`dataFrom: accepted`) —
     say so.
   - `exact` + `unresolved`: the checklist gives the name no status (e.g. name
     of uncertain application); report it as unresolved, never as accepted.
   - `ambiguous`: list every candidate with its authorship, accepted name and
     Reflora link, and ask which one the user means — by author for
     homonyms, by spelling when the warning is `hybrid_spelling_variant`
     (same author, spelt with and without `×`).
   - `outside_checklist`: the name exists in the JBRJ name system but is not in
     the checklist; give the Reflora link, no status.
   - `suggestion`: the name was not found; offer `suggestions` as possible
     spellings and let the user confirm. Never treat a suggestion as a match.
   - `not_found`: not in the Flora e Funga do Brasil.
   - Mention every entry in `warnings` (`author_mismatch`, `homonyms_converge`,
     `hybrid_spelling_variant`, `accepted_unresolved`). With
     `hybrid_spelling_variant`, say the checklist lists the name both with and
     without the hybrid sign, with different statuses.
   - Quote API values verbatim where they carry meaning (`Endemica`,
     `Não endemica`, domain names) and cite the Reflora link (`references`).

4. **Batch runs**: report the output file path and the stderr summary
   (counts per `matchType` and `taxonomicStatus`), then point at the rows that
   need the user: `ambiguous`, `suggestion`, `not_found`, and any `warnings`.
   Column definitions: [`references/output.md`](references/output.md).

## When to read the references

- [`references/output.md`](references/output.md) — reading the JSON, the
  `fb_*` batch columns, the status/value translation table to Darwin Core and
  Portuguese.
- [`references/matching.md`](references/matching.md) — explaining *why* a name
  matched, did not match, or matched with a warning.
- [`references/api.md`](references/api.md) — endpoint behaviour and quirks,
  for calls the script does not cover or when the service behaves unexpectedly.

## Related skills

- `biohousekeeper` — restructure the spreadsheet first when names are packed
  with other data or the columns are not Darwin Core; then run `validate`.
- `darwin-core` — mapping the `fb_*` columns into a DwC-A Taxon or Occurrence
  file.
- `fauna-br` — the equivalent skill for animals.
