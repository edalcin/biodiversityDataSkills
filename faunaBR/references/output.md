# Output of `fauna_br.py`

## `name` — one result object

| Field | Meaning |
|---|---|
| `input` / `normalizedName` | the name as given / after cleaning |
| `canonicalName` / `authorship` | name without subgenus / author citation |
| `matchType` | how the name was found — see below |
| `rank` | `species`, `subspecies`, `genus`, `family`, `order`… |
| `taxonomicStatus` | `accepted`, `synonym`, or `null` when no single record matched |
| `record` | the matched checklist record (Darwin Core names, empty fields omitted) |
| `accepted` | for a synonym: the accepted record |
| `dataFrom` | `self` or `accepted` — whose record `data` describes |
| `data` | `endemicBrazil`, `epicontinentalDomain`, `marineDomain`, `environment`, `stateProvince`, `stateProvinceUncertain`, `country`, `establishmentMeans`, `lifeForm`, `habitat`, `vernacularName`, `animalHosts`, `plantHosts`, `animalSymbionts`, `synonyms` |
| `warnings` | see below |
| `candidates` | for `ambiguous`: each record with taxonID, authorship, status, accepted name and link |
| `suggestions` | for `suggestion`: up to 3 close spellings |

### `matchType`

| Value | Meaning | Answer as |
|---|---|---|
| `exact` | one record with this name, or homonyms that all lead to one accepted name | found |
| `ambiguous` | homonyms leading to different accepted names, or a synonym of several accepted names (`multiple_accepted`) | ask which one |
| `suggestion` | nothing found; close spellings exist | "did you mean…?" — never applied |
| `not_found` | nothing found, no close spelling | not in the catalogue |

### `warnings`

| Value | Meaning |
|---|---|
| `subgenus_differs` | the catalogue places the species in another subgenus, or in one the user did not write; same name |
| `author_mismatch` | the authorship given does not match the record's |
| `homonyms_converge` | several records share the name but lead to one accepted name |
| `synonym_chain` | the accepted name was reached through other synonyms |
| `multiple_accepted` | a synonym of several accepted names |
| `accepted_unresolved` | a synonym whose accepted name the catalogue does not resolve; no data |
| `open_nomenclature` | `cf.`, `aff.`, `sp.`… ignored when matching |

## Values

| Field | Values | Portuguese |
|---|---|---|
| `taxonomicStatus` | `accepted` / `synonym` | aceito (válido) / sinônimo |
| `endemicBrazil` | `true` / `false` / `null` | endêmica do Brasil / não endêmica / não informado |
| `establishmentMeans` | `native`, `introduced`, `uncertain` | nativa, introduzida, incerta |
| `environment` | `EPICONTINENTAL`, `MARINHO` | continental (terrestre e água doce), marinho |
| `epicontinentalDomain` | `AMAZONIA`, `CAATINGA`, `CERRADO`, `MATA_ATLANTICA`, `PAMPA`, `PANTANAL`, and river basins `BACIA_…` | domínios fitogeográficos e bacias |
| `marineDomain` | `SUDESTE_BRASILEIRO`, `NORDESTE_BRASILEIRO`, `LESTE_BRASILEIRO`, `AMAZONIA`, `RIO_GRANDE`… | ecorregiões marinhas |
| `lifeForm` | `VIDA_LIVRE_INDIVIDUAL`, `HERBIVORO`, `PREDADOR`, `ENDOPARASITO`, `ECTOPARASITO`, `COLONIAL`, `EUSSOCIAL`, `SESSIL`, `POLINIZADOR`… | forma de vida |
| `habitat` | `TERRESTRE`, `AGUA_DOCE`, `MARINHO`, `ARBOREO`, `FOSSORIAL`, `CAVERNICOLA`… | habitat/substrato |

`stateProvinceUncertain` lists states where occurrence is doubtful; never
report them as confirmed. "Endemic to the Cerrado" is not a field:
`--endemic --domain Cerrado` returns species endemic to Brazil that occur in
the Cerrado, possibly elsewhere too. Say so.

## `family` / `genus` — species list

`{family, genus, filters, count, countByRank, warnings, species: [...]}`.
Each species has `taxonID`, `scientificName`, `taxonRank`, `genus`,
`taxonomicStatus`, `acceptedNameUsage`, `references`, plus the distribution or
life-form fields of the filters used.

| Warning | Meaning |
|---|---|
| `distribution_filters_apply_to_accepted_names_only` | synonyms were dropped |
| `uncertain_state_records_left_out: N` | N species have only a doubtful record in the state |
| `genus_in_several_families: …` | homonymous genera; narrow with `--family` |

## `validate` — annotated sheet

Original columns untouched; appended columns below. Multi-valued cells joined
with ` | `; `fn_warnings` joined with `;`.

| Column | Content |
|---|---|
| `fn_normalizedName` | cleaned input |
| `fn_matchType` | see `matchType` |
| `fn_taxonID`, `fn_scientificName`, `fn_taxonomicStatus` | the matched record |
| `fn_acceptedNameUsage`, `fn_acceptedNameUsageID` | accepted name, for synonyms |
| `fn_family` | family |
| `fn_endemicBrazil`, `fn_epicontinentalDomain`, `fn_marineDomain`, `fn_environment`, `fn_stateProvince` | from the accepted name when the row is a synonym |
| `fn_warnings` | see `warnings` |
| `fn_suggestions` | close spellings (`suggestion`) or candidates (`ambiguous`: `name [status -> accepted]`) |
| `fn_references` | catalogue page |

`--full` adds `fn_taxonRank`, `fn_nomenclaturalStatus`,
`fn_establishmentMeans`, `fn_country`, `fn_stateProvinceUncertain`,
`fn_lifeForm`, `fn_habitat`, `fn_vernacularName`, `fn_animalHosts`,
`fn_plantHosts`, `fn_animalSymbionts`, `fn_phylum`, `fn_class`, `fn_order`,
`fn_higherClassification`, `fn_namePublishedInYear`,
`fn_bibliographicCitation`.

Name column: `--column`, else the first header matching (case/accent
insensitive) `scientificName`, `scientific_name`, `nome_cientifico`,
`nome científico`, `species`, `especie`, `taxon`, `nome`. An authorship column
(`scientificNameAuthorship`, `autor`, `author`, or `--author-column`) is
appended to the name before matching. Output: `<file>_faunaBR.<ext>` in the
input's format, or `-o`.
