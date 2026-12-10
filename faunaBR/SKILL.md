---
name: fauna-br
description: >
  Catálogo Taxonômico da Fauna do Brasil (CTFB) — validates animal names
  against the official Brazilian checklist (JBRJ web service
  fauna.jbrj.gov.br/rest), tells accepted (valid) names from synonyms and
  follows a synonym to its accepted name, suggests close spellings, and fetches
  the associated data: distribution by state, endemism, continental and marine
  domains, river basins, environment, life form, habitat, vernacular names,
  hosts and symbionts. Also lists the species of a family or genus with filters
  (state, domain, endemic, environment, habitat, life form) and validates whole
  CSV/XLSX name lists. Use whenever the user mentions "Fauna do Brasil",
  "Catálogo Taxonômico da Fauna do Brasil", "CTFB" or "Taxonomic Catalog of the
  Brazilian Fauna", asks whether an animal name is accepted, valid, correct or
  a synonym in Brazil, asks where a Brazilian animal occurs or whether it is
  endemic, asks which species of an animal family/genus occur in a state or
  biome, or wants a spreadsheet of zoological names checked — even without
  naming the service.
license: MIT
compatibility: Python 3.9+ (standard library only; openpyxl optional for .xlsx); network access to fauna.jbrj.gov.br
metadata:
  author: biodiversityDataSkills
  repository: https://github.com/edalcin/biodiversityDataSkills
  source: https://fauna.jbrj.gov.br/rest/
---

# Fauna do Brasil

The **Catálogo Taxonômico da Fauna do Brasil** is the official checklist of the
animals of Brazil, hosted by the Jardim Botânico do Rio de Janeiro (JBRJ). This
skill answers through its public web service only — every fact comes from a
live call made by `scripts/fauna_br.py`. Answer from the script's output, never
from memory: names, statuses and distributions change with each revision.

Scope: animals of Brazil. Plants, algae and fungi belong to the
`flora-funga-br` skill; the rules of zoological nomenclature to `iczn`. The
service holds no threat status (ICMBio/IUCN) and no specimen records; say so
when asked.

## Steps

1. **Pick the subcommand** from the question:

   | Question | Command |
   |---|---|
   | one name: is it accepted? synonym of what? where does it occur? | `python faunaBR/scripts/fauna_br.py name "<name>"` |
   | a list or spreadsheet of names | `python faunaBR/scripts/fauna_br.py validate <file> [--full]` |
   | species of a family, optionally filtered | `python faunaBR/scripts/fauna_br.py family <Family> [filters]` |
   | species of a genus, optionally filtered | `python faunaBR/scripts/fauna_br.py genus <Genus> [--family F] [filters]` |

   Filters: `--uf PR`, `--domain "Mata Atlântica"` (also river basins, e.g.
   `"bacia Paraná"`), `--marine-domain "Sudeste brasileiro"`,
   `--environment epicontinental|marinho`, `--endemic`,
   `--life-form predador`, `--habitat cavernicola`,
   `--status accepted|synonym|all` (default `accepted`). Pass the name exactly
   as the user wrote it: the script handles case, subgenus, authorship and
   `cf.`/`sp.` itself.

2. **Run it** and read the JSON on stdout. Exit codes: `0` done (a `not_found`
   is a result), `1` web service unreachable — tell the user the JBRJ service
   is down and to retry later, `2` usage/input error — the message on stderr
   says what to fix. Run one command at a time: the service is small and
   parallel runs overload it.

3. **Answer** in the user's language, led by `matchType` and `taxonomicStatus`
   (meanings and wording: [`references/output.md`](references/output.md)):
   - `exact` + `accepted`: the name is accepted — zoologists say *valid*
     ("válido"); give the full name with authorship and the family.
   - `exact` + `synonym`: name the accepted name (`accepted.scientificName`);
     associated data then describes the accepted name (`dataFrom: accepted`) —
     say so.
   - `ambiguous`: list every candidate with its authorship, accepted name and
     link, and ask which one the user means. With warning `multiple_accepted`
     the name is a synonym of several accepted names: list them all; choosing
     is a taxonomist's decision.
   - `suggestion`: the name was not found; offer `suggestions` as possible
     spellings and let the user confirm. Never treat a suggestion as a match.
   - `not_found`: the name is not in the catalogue. That does not prove the
     species is absent from Brazil: the catalogue often lacks original
     combinations (*Felis onca* is not found, *Panthera onca* is). Say so.
   - Mention every entry in `warnings`. `subgenus_differs` is informative: the
     catalogue places the same species in the subgenus shown.
   - Empty `data` fields mean the catalogue is silent, not that the species
     is absent; `endemicBrazil: null` is "not informed".
   - Quote API values verbatim where they carry meaning and cite the
     catalogue link (`references`), meant for the user's browser.

4. **Listings**: `count` mixes species and subspecies; give the figures in
   `countByRank`. Report `uncertain_state_records_left_out` when a state filter
   was used.

5. **Batch runs**: report the output file path and the stderr summary
   (counts per `matchType` and `taxonomicStatus`), then point at the rows that
   need the user: `ambiguous`, `suggestion`, `not_found`, and any `warnings`.

## When to read the references

- [`references/output.md`](references/output.md) — reading the JSON, the
  `fn_*` batch columns, value translation to Portuguese.
- [`references/matching.md`](references/matching.md) — explaining *why* a name
  matched, did not match, or matched with a warning.
- [`references/api.md`](references/api.md) — read before writing any call the
  script does not cover: some filters bring the service down.

## Related skills

- `biohousekeeper` — restructure the spreadsheet first when names are packed
  with other data or the columns are not Darwin Core; then run `validate`.
- `darwin-core` — mapping the `fn_*` columns into a DwC-A Taxon or Occurrence
  file.
- `iczn` — availability, priority, homonymy and authorship of animal names.
- `flora-funga-br` — the equivalent skill for plants, algae and fungi.
