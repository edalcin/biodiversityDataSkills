# Fauna do Brasil web service

Base `https://fauna.jbrj.gov.br/rest/` — PostgREST 13, public, no
authentication. Behaviour below was observed live on 2026-12-10; it differs
from the official PDF, whose column names are outdated.

## Views used

| View | Id column | Content |
|---|---|---|
| `v_taxonomia_hierarquia` | `taxonID` (text) | the checklist: name, rank, classification, status, accepted name. About 206,000 records; no distribution |
| `v_distribuicao` | `taxonID` (integer) | one row per country/state, plus one row whose `occurrenceRemarks` is JSON **inside a string**: `endemicBrazil`, `epicontinentalDomain`, `marineDomain`, `environment`, `uncertainLocationIDs` |
| `v_forma_de_vida_e_substrato` | `taxonid` | `lifeform`, `habitat`, values joined with `;` |
| `v_nomes_vernaculares` | `taxonid` | `vernacularname`, `language`, `locality` |
| `v_hospedeiros` | `taxonid` | animal and plant hosts, animal symbionts (not in the PDF) |
| `v_sinonimos` | `taxonid` | synonym `taxonid` -> accepted `relatedresourceid` |

Column names are case-sensitive, and the id is `taxonID` in two views and
`taxonid` in the others.

## Not used, on purpose

- `v_taxon_data`: its `id_taxon` is an internal id, **not** the `taxonID` of
  the other views (*Panthera onca*: 60793 here; `taxonID` 60793 is a fly, the
  jaguar is 60794). Mixing them returns another species' data.
- `mv_relatorio_atividade_usuarios`, `mv_relatorio_contribuicao_usuarios`:
  personal data of the catalogue's contributors. Do not query.
- `mv_planilha_extendida`: carries internal notes of the editors.
- The HTML pages (`/fauna/...`): behind an anti-bot check (Anubis). Links to
  them are for people; scripts do not fetch them.

## Queries

`?column=eq.value`, `like.Abc*`, `in.(1,2,3)`, `not.in.(...)`,
`or=(a.eq.1,b.eq.2)`, `select=a,b`, `limit=n`. No page limit is imposed.

| Query | Time |
|---|---|
| `v_taxonomia_hierarquia` by `genus`, `taxonID` or name | ~0.7 s |
| `v_taxonomia_hierarquia` by large `family` (Cerambycidae, 5,887 records) | ~5 s |
| other views by id, up to 400 ids in one `in.(...)` | ~0.1 s |

**Filters that bring the service down:** never filter `v_taxonomia_hierarquia`
by `acceptedNameUsageID` / `acceptedNameUsage`. They are computed columns: the
server builds the whole view, answers HTTP 504, and later calls get 503. To
list the synonyms of a name use `v_sinonimos?relatedresourceid=eq.<id>`.

## Quirks

- `taxonomicStatus` is `accepted` or `synonym`; nothing else.
- `acceptedNameUsageID` may hold several ids joined with `;`, usually the steps
  of one synonym chain, sometimes several accepted names.
- Some synonyms have no accepted name (290), or an id absent from the
  checklist (about 57).
- `genus` and `subGenus` come apart, but `scientificName` carries both:
  `Aedes (Stegomyia) aegypti (Linnaeus, 1762)`.
- Epithets may hold diacritics or ligatures (`ﬂavipes`): compare folded.
- `VAZIO` in `environment` means empty.
- `bibliographicCitation` carries HTML tags.
- A missing name is HTTP 200 + `[]`; a wrong column is HTTP 400.
