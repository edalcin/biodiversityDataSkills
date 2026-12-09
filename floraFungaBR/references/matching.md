# How `flora_br.py` matches a name

The web service does no cleaning and no fuzzy matching: `/flora/taxon/{q}` is a
raw, case-insensitive **prefix** match on the full name *including authorship*.
So the script does the work client-side, in this order.

## 1. Normalise

- trim and collapse whitespace; remove `%` and `_` (the API treats them as SQL
  wildcards) and `/`;
- hybrid sign: `x sinensis`, `× sinensis` -> `×sinensis` (the API stores `×`
  joined to the next word: `Citrus ×sinensis`, `×Butyagrus alegretensis`);
- rank markers: `ssp.`, `ssp`, `subsp`, `sub.` -> `subsp.`; `var` -> `var.`;
  `forma`, `fo.`, `form.` -> `f.`;
- genus capitalised, epithet lower-case. Authorship is left as written.

## 2. Split canonical name and authorship

Canonical = genus, specific epithet, then each rank marker + epithet. Every
other token is authorship. `Amanita muscaria (L.) Lam. subsp. muscaria` ->
canonical `Amanita muscaria subsp. muscaria`, authorship `(L.) Lam.`.

## 3. Query and keep equal canonical names

`/flora/taxon/{canonical}` returns the name plus every infraspecific name and
homonym that starts with it (`Amanita muscaria` -> 3 records). Keep only
records whose own canonical name equals the input's.

If authorship was given, keep the records whose authorship matches it
tolerantly (accents, spaces, punctuation ignored; `&` = `et`; the given author
may be the tail of the stored one, e.g. `Barroso` matches
`(Nees & Mart.) Barroso`, or the part after `ex`). No record matches ->
warning `author_mismatch`, and matching continues on all records.

## 4. Homonyms

Several records left: if all lead to the same accepted name -> `exact` +
`homonyms_converge` (the accepted record preferred). Otherwise -> `ambiguous`
with every candidate (e.g. `Ocotea umbrosa` Mart. ex Nees -> *Ocotea
tabacifolia*; `Ocotea umbrosa` Kunth -> *Damburneya umbrosa*). The script never
picks one because it is accepted.

## 4b. Hybrid spelling variants

The checklist can hold one taxon spelt with and without the hybrid sign:
`Citrus ×sinensis` (L.) Osbeck is a `SINONIMO` of *Citrus ×aurantium* L.,
while `Citrus sinensis` (L.) Osbeck is `NOME_ACEITO`. When the input carries a
hybrid sign (`×`, or `x` normalised to it), the script also queries the
spelling without it and lets both compete as in step 4, adding warning
`hybrid_spelling_variant`; diverging accepted names give `ambiguous`. Input
without a hybrid sign is not checked for a `×` spelling (that would double
every lookup).

## 5. Synonyms

A `SINONIMO` record carries `acceptednameusage` + `acceptednameusageid`. The
script queries the accepted canonical name once and picks the record by id;
associated data then comes from the accepted record (`dataFrom: accepted`),
because synonym records carry no distribution. If the accepted record is
missing or not `NOME_ACEITO` -> `accepted_unresolved`, data empty. Unresolved
names (`""`) trigger no follow-up.

## 6. Fallbacks when nothing matched

1. `/flora/url/{canonical}` — a faster lookup over the whole JBRJ name table.
   Some names live there but not in the checklist view (e.g. `Ocotea
   auriculata` Lasser, id 622670) -> `outside_checklist`, id and Reflora link
   only.
2. Suggestions: candidates from `/flora/url/{genus}%` (all names of the genus;
   `%` added by the script), or `/flora/url/{first 3 letters}%` when the genus
   itself is misspelt; `difflib` ratio >= 0.85, up to 3 -> `suggestion`.
   Nothing -> `not_found`.

## 7. One-word input

- Ends in `-aceae`, or a traditional family name (Leguminosae, Compositae,
  Gramineae, Palmae, Cruciferae, Umbelliferae, Labiatae, Guttiferae) ->
  family, validated by `/flora/genus/{family}` being non-empty; suggestions
  from `/flora/families`.
- Anything else -> genus, validated by `/flora/url/{genus}` (exact, < 0.2 s);
  suggestions from genera starting with the same 3 letters.
- The genus's own status needs `/flora/taxon/{genus}`, which returns every
  species of the genus (~60 s for *Ocotea*): only with `name --slow-genus`.
