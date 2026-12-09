# Flora e Funga do Brasil web service

Base `https://servicos.jbrj.gov.br/v2/flora/` — public, no authentication.
OpenAPI: `https://servicos.jbrj.gov.br/v2/flora/swagger.yaml`. Behaviour below
was observed live on 2026-12-09.

## Endpoints used

| Endpoint | Returns | Speed |
|---|---|---|
| `GET taxon/{name}` | array of `{taxon, distribuition, specie_profile, vernacular_name, reference, resource_relationship, voucher}` | ~0.3 s + ~0.25 s per extra record; genus-only query slow (*Ocotea*: 256 records, 64 s) |
| `GET url/{name}` | array of `{taxonid, scientificname, references}` over the whole name table; exact canonical match wins, else prefix | <= 0.2 s |
| `GET species/{family}` | flat array of taxon rows (no distribution or profile), all statuses, no paging | Orchidaceae 10,706 rows / 24 MB in 0.7 s |
| `GET species/genus/{genus}` | nested items like `taxon/`, species rank only | slow (*Ocotea*: 61.7 s) |
| `GET genus/{family}` | array of genus names (incl. synonym genera) | 0.15 s |
| `GET families` | array of family names (1,036) | fast |

Not used: `search/{name}` (301 redirect to the Reflora page, silently picks the
first homonym); `herbarium/...` (out of scope; an invalid catalog number
returns HTTP 500 exposing a database error).

## Quirks

- **Prefix match, authorship included**: `Ocotea poros` finds *Ocotea porosa*;
  `Ocotea porosa Barroso` returns `[]` because the stored name is
  `Ocotea porosa (Nees & Mart.) Barroso`. Query canonical names only.
- **SQL wildcards leak**: `_` matches one character, `%` anything
  (`Ocotea%rosa` -> 4 names). Strip them from user input.
- **No cleaning**: a leading or double space returns `[]`; typos return `[]`.
- **Hybrids**: `×` (U+00D7) joined to the next word; `x ` or `× ` -> `[]`.
- **Infraspecific markers** must be the stored ones (`subsp.`, `var.`, `f.`).
- **Not found** is HTTP 200 + `[]`, never 404. A wrong path is HTTP **405**.
- `[]` from `taxon/` does not prove absence: check `url/`.
- `taxonomicstatus` is `NOME_ACEITO`, `SINONIMO` or `""`.
- Bodies are ASCII JSON with `\uXXXX` escapes; decode as JSON, not as text.
- The JSON key is spelled `distribuition` (sic).
- Distribution items: `{countrycode, locationid: "BR-PR", establishmentmeans,
  occurrenceremarks: {endemism, phytogeographicDomain: [...]}}`.
- `specie_profile`: `{lifeForm: [...], habitat: [...], vegetationType: [...]}`
  or `null`.
- No rate-limit headers; a burst of 10 requests all returned 200. The script
  keeps to 4 concurrent requests.
