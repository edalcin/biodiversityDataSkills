# Output of `flora_br.py`

## `name` — one result object

| Field | Meaning |
|---|---|
| `input` | the name exactly as given |
| `normalizedName` | after cleaning (spaces, `%`/`_` removed, `×`, rank markers, case) |
| `canonicalName` / `authorship` | the name split into canonical part and author citation |
| `matchType` | how the name was found — see below |
| `rank` | `taxonrank` of the record (`ESPECIE`, `VARIEDADE`, `SUB_ESPECIE`, `FORMA`...), or `FAMILIA` / `GENERO` for one-word input |
| `taxonomicStatus` | `accepted`, `synonym`, `unresolved`, or `null` when no record matched |
| `taxonomicStatusRaw` | the API value (`NOME_ACEITO`, `SINONIMO`, `""`) |
| `record` | the matched checklist record (API fields, lower-case Darwin Core names) |
| `accepted` | for a synonym: the accepted record, fetched once |
| `dataFrom` | `self` or `accepted` — whose record `data` describes |
| `data` | flattened blocks: `endemism`, `phytogeographicDomain`, `stateProvince`, `establishmentMeans`, `lifeForm`, `habitat`, `vegetationType`, `vernacularName`, `references`, `relationships`, `vouchers` |
| `warnings` | `author_mismatch`, `homonyms_converge`, `hybrid_spelling_variant`, `accepted_unresolved` |
| `candidates` | for `ambiguous`: every competing record with taxonID, authorship, status, accepted name and Reflora link |
| `suggestions` | for `suggestion`: up to 3 close spellings from the Flora |

### `matchType`

| Value | Meaning | Answer as |
|---|---|---|
| `exact` | one checklist record with the same canonical name (author breaks homonym ties), or homonyms that all lead to the same accepted name | found |
| `ambiguous` | competing records leading to different accepted names: homonyms (same canonical name, different authors) or hybrid spelling variants (with and without `×`, warning `hybrid_spelling_variant`) | ask which author (homonyms) or which spelling (hybrid variants) |
| `outside_checklist` | known to the JBRJ name system (`/flora/url`) but absent from the checklist view | exists, no status |
| `suggestion` | nothing found; close spellings exist | "did you mean…?" — never applied |
| `not_found` | nothing found, no close spelling | not in the Flora e Funga do Brasil |

### `warnings`

| Value | Meaning |
|---|---|
| `author_mismatch` | the authorship given does not match the record's; the name still matched on its canonical part |
| `homonyms_converge` | several records share the name but all lead to the same accepted name |
| `hybrid_spelling_variant` | the input had a hybrid sign and records spelt without it were also considered (the checklist may list both spellings with different statuses) |
| `accepted_unresolved` | a synonym whose accepted record could not be fetched, or is itself not accepted; `data` is empty |

## Status and value translation

| API value | `taxonomicStatus` | Darwin Core `taxonomicStatus` | Portuguese |
|---|---|---|---|
| `NOME_ACEITO` | `accepted` | `accepted` | nome aceito |
| `SINONIMO` | `synonym` | `synonym` | sinônimo |
| `""` (empty) | `unresolved` | `doubtful` | sem status (ex.: nome de aplicação incerta) |

Other values kept verbatim:

| Field | Values seen | Meaning |
|---|---|---|
| `nomenclaturalstatus` | `NOME_CORRETO` (correct name), `NOME_LEGITIMO_MAS_INCORRETO` (legitimate but not the correct name for the taxon), `NOME_ILEGITIMO` (illegitimate), `NOME_APLICACAO_INCERTA` (uncertain application), `NOME_MAL_APLICADO` (misapplied: Brazilian records under this name belong to other taxa; no accepted name is given, so each record needs re-identification), … | nomenclatural status (Darwin Core `nomenclaturalStatus`); explains why a name is `unresolved` |
| `endemism` | `Endemica`, `Não endemica` | endemic to Brazil or not — not endemism to a domain or state |
| `establishmentMeans` | `Nativa`, `Exótica`, … | Darwin Core `establishmentMeans` |
| `phytogeographicDomain` | `Amazônia`, `Caatinga`, `Cerrado`, `Mata Atlântica`, `Pampa`, `Pantanal` | Brazilian phytogeographic domains |
| `relationship` | `Tem como sinônimo BASIONIMO` / `HOMOTIPICO` / `HETEROTIPICO` … | synonym type, read from the accepted name's side |

"Endemic to the Cerrado" is not a field: `--endemic --domain Cerrado` returns
species endemic to Brazil that occur in the Cerrado, possibly in other domains
too. Say so when the user asks for endemism to a domain.

## `family` / `genus` — species list

`{family, genus, filters, count, warnings, species: [...]}`; each species has
`taxonID`, `scientificName`, `taxonRank`, `genus`, `taxonomicStatus`,
`acceptedNameUsage`, `references`, plus `endemism`, `phytogeographicDomain`,
`stateProvince`, `lifeForm` when a distribution/profile filter was used.
Distribution/profile filters apply to accepted names only (one extra call per
species, 4 concurrent); warning `distribution_filters_apply_to_accepted_names_only`
says synonyms were dropped.

## `validate` — annotated sheet

Original columns untouched; appended columns, named after Darwin Core terms.
Multi-valued cells joined with ` | `; `fb_warnings` joined with `;`.

| Column | Content |
|---|---|
| `fb_normalizedName` | cleaned input |
| `fb_matchType` | see `matchType` |
| `fb_taxonID` | Flora id (`FB` + id in Reflora links) |
| `fb_scientificName` | full name with authorship, as stored |
| `fb_taxonomicStatus` / `fb_taxonomicStatusRaw` | normalised / API value |
| `fb_acceptedNameUsage` / `fb_acceptedNameUsageID` | accepted name, for synonyms |
| `fb_family` | family |
| `fb_endemism`, `fb_phytogeographicDomain`, `fb_stateProvince` | from the accepted name when the row is a synonym |
| `fb_warnings` | see `warnings` |
| `fb_suggestions` | close spellings (`suggestion`) or candidates (`ambiguous`: `name [status -> accepted]`) |
| `fb_references` | Reflora page |

`--full` adds `fb_nomenclaturalStatus`, `fb_establishmentMeans`, `fb_lifeForm`,
`fb_habitat`, `fb_vegetationType`, `fb_vernacularName`,
`fb_higherClassification`, `fb_namePublishedIn`.

Name column: `--column`, else the first header matching (case/accent
insensitive) `scientificName`, `scientific_name`, `nome_cientifico`,
`nome científico`, `species`, `especie`, `taxon`, `nome`. An authorship column
(`scientificNameAuthorship`, `autor`, `author`, or `--author-column`) is
appended to the name before matching. Output: `<file>_floraFungaBR.<ext>` in
the input's format, or `-o`.
