#!/usr/bin/env python3
"""fauna_br.py - query and validate names against the Catálogo Taxonômico da Fauna do Brasil.

Web service: https://fauna.jbrj.gov.br/rest/ (JBRJ, PostgREST, no authentication).
Standard library only; reading/writing .xlsx needs the optional `openpyxl`.

Subcommands:
  name "<name>"             single lookup, every block the API returns
  validate <file>           batch CSV/TSV/XLSX validation, writes an annotated copy
  family <family> [filters] species of a family
  genus <genus> [filters]   species of a genus

Exit codes: 0 done (not_found rows are results, not failures);
            1 network/API error after retries; 2 usage or input error.
"""
import argparse
import csv
import difflib
import http.client
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

BASE = "https://fauna.jbrj.gov.br/rest/"
PAGE = "https://fauna.jbrj.gov.br/fauna/faunadobrasil/"
USER_AGENT = "faunaBR-skill/1.0 (+https://github.com/edalcin/biodiversityDataSkills)"
TIMEOUT = 120
RETRIES = 3
WORKERS = 4
CHUNK = 150       # taxon ids per in.(...) filter, keeps URLs short
MAX_HOPS = 5      # synonym -> synonym -> ... -> accepted
SUGGEST_N = 3
SUGGEST_CUTOFF = 0.85
MULTI_SEP = " | "

TAXA = "v_taxonomia_hierarquia"
RANK_MARKERS = {"subsp.", "subsp", "ssp.", "ssp", "var.", "var", "f.", "forma"}
OPEN_NOMENCLATURE = {"cf.", "cf", "aff.", "aff", "nr.", "gr."}
UNNAMED = {"sp.", "sp", "spp.", "spp"}
AUTHOR_PARTICLES = {"de", "da", "do", "dos", "das", "van", "von", "der", "den", "ex", "et", "in", "la", "le",
                    "du", "di", "del", "della", "y", "e", "and", "non", "nec", "zu", "zur", "ter"}
STATES = set("AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split())
NAME_HEADERS = ["scientificname", "scientific_name", "nome_cientifico", "nome cientifico",
                "species", "especie", "taxon", "nome"]
AUTHOR_HEADERS = ["scientificnameauthorship", "autor", "author"]


class ApiError(Exception):
    """Network or API failure after retries (exit 1)."""


class UsageError(Exception):
    """Bad usage or unreadable input (exit 2)."""


# --------------------------------------------------------------------------- HTTP

@lru_cache(maxsize=None)
def _get(view, query_string):
    """GET one view with a PostgREST query; parsed JSON. Cached per run."""
    url = BASE + view + "?" + query_string
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    delay = 1.0
    for attempt in range(1, RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                if "json" not in (resp.headers.get("Content-Type") or ""):
                    # The catalogue's HTML pages sit behind an anti-bot check. Should it ever
                    # cover /rest/, stop here: evading it is not an option.
                    raise ApiError("not JSON, probably an anti-bot page, for %s" % url)
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or exc.code == 504 or attempt == RETRIES:  # 504: too heavy, do not pile on
                raise ApiError("HTTP %s for %s" % (exc.code, url))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if attempt == RETRIES:
                raise ApiError("%s for %s" % (exc, url))
        time.sleep(delay)
        delay *= 2
    raise ApiError("unreachable: " + url)


def query(view, **filters):
    """query(view, genus="eq.Aedes"); PostgREST's `or` is passed as or_."""
    return _get(view, urllib.parse.urlencode({k.rstrip("_"): v for k, v in filters.items()}, safe="(),.*"))


def by_ids(view, column, ids):
    """Rows of a view for many taxa, CHUNK ids per call, grouped by taxon id (str)."""
    ids = sorted({str(i) for i in ids if str(i).isdigit()})
    chunks = [ids[i:i + CHUNK] for i in range(0, len(ids), CHUNK)]
    out = {}
    with ThreadPoolExecutor(WORKERS) as pool:
        for rows in pool.map(lambda c: query(view, **{column: "in.(%s)" % ",".join(c)}), chunks):
            for r in rows:
                out.setdefault(str(r[column]), []).append(r)
    return out


def taxa_by_ids(ids):
    return {i: rows[0] for i, rows in by_ids(TAXA, "taxonID", ids).items()}


# --------------------------------------------------------------------------- names

def _fold(text):
    """Case-, accent- and ligature-insensitive form."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def _word(tok):
    """Letters (accents included) and inner hyphens only."""
    return bool(re.fullmatch(r"[^\W\d_]+(-[^\W\d_]+)*", tok))


def _is_epithet(tok):
    return _word(tok) and tok == tok.lower() and tok not in AUTHOR_PARTICLES


def _is_subgenus(tok):
    return len(tok) > 3 and tok[0] == "(" and tok[-1] == ")" and _word(tok[1:-1])


def parse(raw):
    """Split an input name into its parts: genus, subgenus, epithets, authorship.

    `genus` holds the only word of a one-word name of any rank."""
    text = re.sub(r"[%_*\"/]", " ", raw or "")
    tokens = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", text)).split()
    p = {"genus": "", "subgenus": "", "epithets": [], "authorship": "", "open": False}
    kept = []
    for i, tok in enumerate(tokens):
        low = tok.lower()
        if i and low in OPEN_NOMENCLATURE:
            p["open"] = True
        elif i and low in UNNAMED:
            p["open"] = True
            break
        else:
            kept.append(tok)
    tokens = kept
    if not tokens or not _word(tokens[0]):
        return p
    p["genus"] = tokens[0][:1].upper() + tokens[0][1:].lower()
    i = 1
    if i < len(tokens) and _is_subgenus(tokens[i]):
        p["subgenus"] = tokens[i][1:-1].capitalize()
        i += 1
    if i < len(tokens) and _epithet_any_case(tokens, i):
        p["epithets"].append(tokens[i].lower())
        i += 1
        if i + 1 < len(tokens) and tokens[i].lower() in RANK_MARKERS and _is_epithet(tokens[i + 1]):
            i += 1
        if i < len(tokens) and _is_epithet(tokens[i]):
            p["epithets"].append(tokens[i])
            i += 1
    p["authorship"] = " ".join(tokens[i:])
    return p


def _epithet_any_case(tokens, i):
    """A species epithet, also when typed as ONCA or Onca. `Panthera Oken` stays genus + author:
    a capitalised word is an epithet only when an author citation follows it."""
    tok = tokens[i]
    if _is_epithet(tok):
        return True
    if not _word(tok) or tok.lower() in AUTHOR_PARTICLES:
        return False
    if tok.isupper() and len(tok) > 2:
        return True
    return i + 1 < len(tokens) and bool(re.match(r"\(?[A-ZÀ-Þ]", tokens[i + 1]))


def canonical(genus, epithets):
    return " ".join([genus] + [e for e in epithets if e])


def normalized(p):
    parts = [p["genus"], "(%s)" % p["subgenus"] if p["subgenus"] else "", *p["epithets"], p["authorship"]]
    return " ".join(x for x in parts if x)


def record_canonical(r):
    """Canonical name of a checklist record, subgenus left out."""
    if r.get("specificEpithet"):
        return canonical(r["genus"], [r["specificEpithet"].strip(), (r.get("infraspecificEpithet") or "").strip()])
    return (r.get("scientificName") or "").split(" ")[0]


def _author_parts(text):
    """(letters, year): parentheses, punctuation, `&`/`et`/`and` and ", non (...)" ignored."""
    text = re.split(r",?\s+(?:non|nec)\s", text or "")[0]
    year = re.search(r"\b(?:1[7-9]|20)\d\d\b", text)
    letters = re.sub(r"\s(?:et|and|e|y)\s", " & ", _fold(text))
    return re.sub(r"[^a-z]", "", letters), year.group(0) if year else ""


def author_matches(given, stored):
    (g, gy), (s, sy) = _author_parts(given), _author_parts(stored)
    if gy and sy and gy != sy:
        return False
    if not g or g == s:
        return True
    if min(len(g), len(s)) < 3:
        return False
    # tail: "Thomas, 1914" for "O. Thomas, 1914"; head: "Smith" for "Smith in Jones"
    return s.endswith(g) or g.endswith(s) or _fold(stored).lstrip("( ").startswith(_fold(given) + " in ")


# --------------------------------------------------------------------------- checklist lookups

def genus_rows(genus):
    """Every checklist record placed in a genus, all ranks and statuses."""
    return query(TAXA, genus="eq." + genus)


def word_rows(word):
    """Records above species rank named by one word (genus, family, order...)."""
    rows = query(TAXA, taxonRank="not.in.(species,subspecies,subgenus)",
                 or_='(scientificName.eq.%s,scientificName.like."%s *")' % (word, word))
    # "Cyclopoida Incertae sedis" is a placeholder for unplaced families, not the name Cyclopoida
    return [r for r in rows if not _fold(r["scientificName"]).endswith(" incertae sedis")
            and _fold(r["scientificName"][len(word):]) in ("", _fold(r.get("scientificNameAuthorship")))]


def accepted_ids(r):
    """Ids a synonym points at: the API joins several with `;`."""
    return [i for i in (r.get("acceptedNameUsageID") or "").split(";") if i.isdigit()]


def is_accepted(r):
    return r.get("taxonomicStatus") == "accepted"


def follow(r):
    """Follow a synonym to the accepted record(s): (records, number of hops)."""
    seen, frontier, found, hops = {r["taxonID"]}, accepted_ids(r), {}, 0
    while frontier and hops < MAX_HOPS:
        hops += 1
        targets = taxa_by_ids(i for i in frontier if i not in seen)
        seen.update(frontier)
        frontier = []
        for i, t in targets.items():
            if is_accepted(t):
                found[i] = t
            else:
                frontier += [n for n in accepted_ids(t) if n not in seen]
    return list(found.values()), hops


# --------------------------------------------------------------------------- associated data

def _add(lst, value):
    if value and value not in lst:
        lst.append(value)


def fetch_data(ids, blocks):
    """Associated data of many taxa, keyed by id. Blocks: dist, form, vern, host."""
    ids = list(ids)
    dist = by_ids("v_distribuicao", "taxonID", ids) if "dist" in blocks else {}
    form = by_ids("v_forma_de_vida_e_substrato", "taxonid", ids) if "form" in blocks else {}
    vern = by_ids("v_nomes_vernaculares", "taxonid", ids) if "vern" in blocks else {}
    host = by_ids("v_hospedeiros", "taxonid", ids) if "host" in blocks else {}
    return {i: _summarize(dist.get(i, []), form.get(i, []), vern.get(i, []), host.get(i, [])) for i in ids}


def _summarize(dist, form, vern, host):
    d = {"endemicBrazil": None, "epicontinentalDomain": [], "marineDomain": [], "environment": [],
         "stateProvince": [], "stateProvinceUncertain": [], "country": [], "establishmentMeans": [],
         "lifeForm": [], "habitat": [], "vernacularName": [], "animalHosts": [], "plantHosts": [],
         "animalSymbionts": []}
    for row in dist:
        loc = row.get("locationID") or ""
        if loc.startswith("BR-"):
            _add(d["stateProvince"], loc[3:])
        _add(d["country"], (row.get("country") or "").upper())
        _add(d["establishmentMeans"], row.get("establishmentMeans"))
        try:
            rem = json.loads(row.get("occurrenceRemarks") or "{}")
        except ValueError:
            continue
        if rem.get("endemicBrazil") is not None:
            d["endemicBrazil"] = rem["endemicBrazil"]
        for key in ("epicontinentalDomain", "marineDomain", "environment"):
            for v in rem.get(key) or []:
                if v != "VAZIO":  # the API's "empty" marker
                    _add(d[key], v)
        for v in rem.get("uncertainLocationIDs") or []:
            _add(d["stateProvinceUncertain"], v.replace("BR-", ""))
    for row in form:
        for key, col in (("lifeForm", "lifeform"), ("habitat", "habitat")):
            for v in (row.get(col) or "").split(";"):
                _add(d[key], v.strip())
    for row in vern:
        if row.get("vernacularname"):
            extra = ", ".join(x for x in (row.get("language"), row.get("locality")) if x)
            _add(d["vernacularName"], row["vernacularname"] + (" (%s)" % extra if extra else ""))
    for row in host:
        for key, col in (("animalHosts", "animalhostnames"), ("plantHosts", "vegetalhostnames"),
                         ("animalSymbionts", "animalsymbiontnames")):
            _add(d[key], row.get(col))
    d["stateProvince"].sort()
    d["stateProvinceUncertain"].sort()
    return d


def synonyms_of(taxon_id):
    # Never filter v_taxonomia_hierarquia by acceptedNameUsageID: it is a computed column, the
    # server builds the whole view and times out (HTTP 504). v_sinonimos answers in 0.05 s.
    links = query("v_sinonimos", relatedresourceid="eq." + taxon_id)
    names = taxa_by_ids(r["taxonid"] for r in links)
    return [{"taxonID": i, "scientificName": r["scientificName"]} for i, r in sorted(names.items())
            if not is_accepted(r)]


# --------------------------------------------------------------------------- matching

def resolve(raw):
    """Resolve one input name, without associated data (see references/output.md)."""
    p = parse(raw)
    res = {"input": raw, "normalizedName": normalized(p), "canonicalName": canonical(p["genus"], p["epithets"]),
           "authorship": p["authorship"], "matchType": "not_found", "rank": None, "taxonomicStatus": None,
           "record": None, "accepted": None, "dataFrom": None, "data": None,
           "warnings": ["open_nomenclature"] if p["open"] else [], "candidates": [], "suggestions": []}
    if not p["genus"]:
        return res
    if not p["epithets"]:
        return _resolve_one_word(res, p)

    target = _fold(res["canonicalName"])
    pool = [r for r in genus_rows(p["genus"]) if r.get("specificEpithet")]
    rows = [r for r in pool if _fold(record_canonical(r)) == target]
    if rows:
        return _resolve_rows(res, rows, p)
    res["suggestions"] = suggest(res["canonicalName"], pool)
    if res["suggestions"]:
        res["matchType"] = "suggestion"
    return res


def _resolve_one_word(res, p):
    if p["subgenus"]:
        rows = [r for r in genus_rows(p["genus"])
                if r["taxonRank"] == "subgenus" and _fold(r.get("subGenus")) == _fold(p["subgenus"])]
        if rows:
            res["canonicalName"] = "%s (%s)" % (p["genus"], p["subgenus"])
            return _resolve_rows(res, rows, p)
        # "Panthera (Oken)": not a subgenus but an author in parentheses
        p = dict(p, subgenus="", authorship=("(%s) %s" % (p["subgenus"], p["authorship"])).strip())
        res["authorship"] = p["authorship"]
    rows = word_rows(p["genus"])
    bare = p["authorship"]
    if _word(bare) and bare.lower() not in AUTHOR_PARTICLES and \
            not any(author_matches(bare, r.get("scientificNameAuthorship")) for r in rows):
        # "Panthera Onca": a capitalised epithet looked like an author
        alt = resolve(p["genus"] + " " + bare.lower())
        if alt["matchType"] in ("exact", "ambiguous"):
            return dict(alt, input=res["input"], warnings=res["warnings"] + alt["warnings"])
    if rows:
        return _resolve_rows(res, rows, p)
    near = query(TAXA, taxonRank="not.in.(species,subspecies,subgenus)",
                 scientificName="like.%s*" % p["genus"][:3], select="scientificName")
    names = sorted({r["scientificName"].split(" ")[0] for r in near} - {""})
    res["suggestions"] = difflib.get_close_matches(p["genus"], names, SUGGEST_N, SUGGEST_CUTOFF)
    res["matchType"] = "suggestion" if res["suggestions"] else "not_found"
    return res


def suggest(name, pool):
    """Close spellings among the records of the genus, or of genera spelt like it."""
    if not pool:
        genus = name.split(" ")[0]
        near = query(TAXA, taxonRank="eq.genus", scientificName="like.%s*" % genus[:3], select="genus")
        genera = sorted({r["genus"] for r in near if r.get("genus")})
        for g in difflib.get_close_matches(genus, genera, SUGGEST_N, SUGGEST_CUTOFF - 0.1):
            pool = pool + genus_rows(g)
    names = sorted({record_canonical(r) for r in pool if r.get("specificEpithet")})
    return difflib.get_close_matches(name, names, SUGGEST_N, SUGGEST_CUTOFF)


def _resolve_rows(res, rows, p):
    if p["authorship"]:
        matching = [r for r in rows if author_matches(p["authorship"], r.get("scientificNameAuthorship"))]
        if matching:
            rows = matching
        else:
            res["warnings"].append("author_mismatch")
    if p["epithets"] and p["subgenus"]:
        rows = [r for r in rows if _fold(r.get("subGenus")) == _fold(p["subgenus"])] or rows

    followed = {r["taxonID"]: ([r], 0) if is_accepted(r) else follow(r) for r in rows}
    keys = {frozenset(a["taxonID"] for a in followed[r["taxonID"]][0]) or r["taxonID"] for r in rows}
    if len(keys) > 1:
        res["matchType"] = "ambiguous"
        res["candidates"] = [_candidate(r, followed[r["taxonID"]][0]) for r in rows]
        return res
    if len(rows) > 1:
        res["warnings"].append("homonyms_converge")
        rows = sorted(rows, key=lambda r: not is_accepted(r))
    r = rows[0]
    found, hops = followed[r["taxonID"]]
    res.update(matchType="exact", record=_record(r), rank=r.get("taxonRank"),
               taxonomicStatus=r.get("taxonomicStatus") or "unresolved")
    if p["epithets"] and _fold(r.get("subGenus")) != _fold(p["subgenus"]):
        res["warnings"].append("subgenus_differs")
    if is_accepted(r):
        res["dataFrom"] = "self"
        return res
    if not found:
        res["warnings"].append("accepted_unresolved")
        return res
    if hops > 1:
        res["warnings"].append("synonym_chain")
    if len(found) > 1:
        res["matchType"] = "ambiguous"
        res["warnings"].append("multiple_accepted")
        res["candidates"] = [_candidate(a, [a]) for a in found]
        return res
    res["accepted"] = _record(found[0])
    res["dataFrom"] = "accepted"
    return res


def _record(r):
    """A checklist record without empty fields, plus its public page."""
    out = {k: re.sub(r"<[^>]+>", "", v).strip() if isinstance(v, str) else v for k, v in r.items() if v}
    out["references"] = PAGE + r["taxonID"]
    return out


def _candidate(r, accepted):
    others = [a for a in accepted if a["taxonID"] != r["taxonID"]]
    return {"taxonID": r["taxonID"], "scientificName": r["scientificName"],
            "authorship": r.get("scientificNameAuthorship"), "taxonomicStatus": r.get("taxonomicStatus"),
            "family": r.get("family"),
            "acceptedNameUsage": MULTI_SEP.join(a["scientificName"] for a in others) or None,
            "acceptedNameUsageID": MULTI_SEP.join(a["taxonID"] for a in others) or None,
            "references": PAGE + r["taxonID"]}


def data_id(res):
    """Id of the taxon whose associated data describes this result, or None."""
    if not res["dataFrom"]:
        return None
    return res["record" if res["dataFrom"] == "self" else "accepted"]["taxonID"]


def lookup(raw):
    """One name with every block."""
    res = resolve(raw)
    tid = data_id(res)
    if tid:
        res["data"] = fetch_data([tid], ("dist", "form", "vern", "host"))[tid]
        res["data"]["synonyms"] = synonyms_of(tid)
    return res


# --------------------------------------------------------------------------- family / genus

def list_species(args, family=None, genus=None):
    family = family.strip().capitalize() if family else None
    if args.uf and args.uf.upper() not in STATES:
        raise UsageError("unknown state code: %s" % args.uf)
    for word in (family, genus):
        if word and not _word(word):
            raise UsageError("not a family or genus name: %s" % word)
    rows = genus_rows(genus) if genus else query(TAXA, family="eq." + family)
    if genus and family:
        rows = [r for r in rows if r.get("family") == family]
    if not rows:
        hint = resolve(genus or family)["suggestions"]
        raise UsageError("%s not found or empty%s" % (
            genus or family, "; did you mean: " + ", ".join(hint) if hint else ""))
    warnings = []
    families = sorted({r["family"] for r in rows if r.get("family")})
    if genus and len(families) > 1:
        warnings.append("genus_in_several_families: " + ", ".join(families))
    rows = [r for r in rows if r["taxonRank"] in ("species", "subspecies")
            and (args.status == "all" or r.get("taxonomicStatus") == args.status)]

    need_dist = any([args.uf, args.domain, args.marine_domain, args.environment, args.endemic])
    need_form = any([args.life_form, args.habitat])
    data = {}
    if need_dist or need_form:
        accepted = [r for r in rows if is_accepted(r)]
        if len(accepted) < len(rows):
            warnings.append("distribution_filters_apply_to_accepted_names_only")
        blocks = (["dist"] if need_dist else []) + (["form"] if need_form else [])
        data = fetch_data([r["taxonID"] for r in accepted], blocks)
        if args.uf:
            uf = args.uf.upper()
            unsure = sum(uf in d["stateProvinceUncertain"] and uf not in d["stateProvince"] for d in data.values())
            if unsure:
                warnings.append("uncertain_state_records_left_out: %d" % unsure)
        rows = [r for r in accepted if _passes(data[r["taxonID"]], args)]
    rows.sort(key=lambda r: r["scientificName"])
    by_rank = {}
    for r in rows:
        by_rank[r["taxonRank"]] = by_rank.get(r["taxonRank"], 0) + 1
    return {"family": family or MULTI_SEP.join(families), "genus": genus, "filters": _filters(args),
            "count": len(rows), "countByRank": by_rank, "warnings": warnings,
            "species": [_species_row(r, data.get(r["taxonID"]), need_dist, need_form) for r in rows]}


def _value_matches(wanted, values):
    wanted = _fold(wanted).replace("_", " ")
    return any(wanted in _fold(v).replace("_", " ") for v in values)


def _passes(d, args):
    if args.uf and args.uf.upper() not in d["stateProvince"]:
        return False
    if args.endemic and d["endemicBrazil"] is not True:
        return False
    return all(not wanted or _value_matches(wanted, d[key]) for wanted, key in (
        (args.domain, "epicontinentalDomain"), (args.marine_domain, "marineDomain"),
        (args.environment, "environment"), (args.life_form, "lifeForm"), (args.habitat, "habitat")))


def _species_row(r, data, dist, form):
    row = {"taxonID": r["taxonID"], "scientificName": r["scientificName"], "taxonRank": r["taxonRank"],
           "genus": r["genus"], "taxonomicStatus": r.get("taxonomicStatus"),
           "acceptedNameUsage": r.get("acceptedNameUsage") or None, "references": PAGE + r["taxonID"]}
    if data and dist:
        for k in ("endemicBrazil", "epicontinentalDomain", "marineDomain", "environment", "stateProvince"):
            row[k] = data[k]
    if data and form:
        row.update(lifeForm=data["lifeForm"], habitat=data["habitat"])
    return row


def _filters(args):
    return {k: v for k, v in {
        "uf": args.uf, "domain": args.domain, "marineDomain": args.marine_domain,
        "environment": args.environment, "endemic": args.endemic or None, "lifeForm": args.life_form,
        "habitat": args.habitat, "status": args.status}.items() if v}


# --------------------------------------------------------------------------- batch

def to_columns(res, full):
    rec, acc, data = res.get("record") or {}, res.get("accepted") or {}, res.get("data") or {}
    src = acc or rec
    endemic = data.get("endemicBrazil")
    suggestions = res["suggestions"] or [
        "%s [%s%s]" % (c["scientificName"], c["taxonomicStatus"],
                       " -> " + c["acceptedNameUsage"] if c.get("acceptedNameUsage") else "")
        for c in res["candidates"]]

    def multi(key):
        return MULTI_SEP.join(data.get(key) or [])

    cols = {
        "fn_normalizedName": res["normalizedName"],
        "fn_matchType": res["matchType"],
        "fn_taxonID": rec.get("taxonID", ""),
        "fn_scientificName": rec.get("scientificName", ""),
        "fn_taxonomicStatus": res["taxonomicStatus"] or "",
        "fn_acceptedNameUsage": acc.get("scientificName") or rec.get("acceptedNameUsage", ""),
        "fn_acceptedNameUsageID": acc.get("taxonID") or rec.get("acceptedNameUsageID", ""),
        "fn_family": src.get("family", ""),
        "fn_endemicBrazil": "" if endemic is None else str(endemic).lower(),
        "fn_epicontinentalDomain": multi("epicontinentalDomain"),
        "fn_marineDomain": multi("marineDomain"),
        "fn_environment": multi("environment"),
        "fn_stateProvince": multi("stateProvince"),
        "fn_warnings": ";".join(res["warnings"]),
        "fn_suggestions": MULTI_SEP.join(suggestions),
        "fn_references": rec.get("references", ""),
    }
    if full:
        cols.update({
            "fn_taxonRank": rec.get("taxonRank", ""),
            "fn_nomenclaturalStatus": rec.get("nomenclaturalStatus", ""),
            "fn_establishmentMeans": multi("establishmentMeans"),
            "fn_country": multi("country"),
            "fn_stateProvinceUncertain": multi("stateProvinceUncertain"),
            "fn_lifeForm": multi("lifeForm"),
            "fn_habitat": multi("habitat"),
            "fn_vernacularName": multi("vernacularName"),
            "fn_animalHosts": multi("animalHosts"),
            "fn_plantHosts": multi("plantHosts"),
            "fn_animalSymbionts": multi("animalSymbionts"),
            "fn_phylum": src.get("phylum", ""),
            "fn_class": src.get("class", ""),
            "fn_order": src.get("order", ""),
            "fn_higherClassification": src.get("higherClassification", ""),
            "fn_namePublishedInYear": rec.get("namePublishedInYear", ""),
            "fn_bibliographicCitation": rec.get("bibliographicCitation", ""),
        })
    return cols


def read_table(path):
    ext = os.path.splitext(path)[1].lower()
    if not os.path.isfile(path):
        raise UsageError("file not found: %s" % path)
    if ext == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise UsageError("reading .xlsx needs openpyxl: pip install -r faunaBR/requirements.txt")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = [["" if v is None else str(v) for v in r] for r in wb.active.iter_rows(values_only=True)]
        wb.close()
        if not rows:
            raise UsageError("empty sheet: %s" % path)
        return rows[0], rows[1:], ext
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            text = fh.read()
    except UnicodeDecodeError:
        with open(path, encoding="latin-1", newline="") as fh:
            text = fh.read()
    if ext in (".tsv", ".tab", ".txt"):
        delim = "\t"
    else:
        try:
            delim = csv.Sniffer().sniff(text[:4096], delimiters=",;\t").delimiter
        except csv.Error:
            delim = ","
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
    if not rows:
        raise UsageError("empty file: %s" % path)
    return rows[0], rows[1:], (ext, delim)


def write_table(path, header, rows, fmt):
    if os.path.splitext(path)[1].lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise UsageError("writing .xlsx needs openpyxl: pip install -r faunaBR/requirements.txt")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(header)
        for r in rows:
            ws.append(r)
        wb.save(path)
        return
    delim = fmt[1] if isinstance(fmt, tuple) else ","
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=delim)
        w.writerow(header)
        w.writerows(rows)


def _find_col(header, explicit, candidates, label, required=True):
    folded = [_fold(h).replace("-", "_") for h in header]
    if explicit:
        target = _fold(explicit).replace("-", "_")
        if target in folded:
            return folded.index(target)
        raise UsageError("%s column '%s' not found. Headers: %s" % (label, explicit, ", ".join(header)))
    for cand in candidates:
        if cand in folded:
            return folded.index(cand)
    if required:
        raise UsageError("no %s column found (use --column). Headers: %s" % (label, ", ".join(header)))
    return None


def validate(args):
    header, rows, fmt = read_table(args.file)
    ni = _find_col(header, args.column, NAME_HEADERS, "name")
    ai = _find_col(header, args.author_column, AUTHOR_HEADERS, "authorship", required=bool(args.author_column))

    def full_name(r):
        name = r[ni] if ni < len(r) else ""
        if ai is not None and ai < len(r) and r[ai].strip() and r[ai].strip() not in name:
            name = name + " " + r[ai]
        return name.strip()

    names = [full_name(r) for r in rows]
    unique = sorted({n for n in names if n})
    print("%d rows, %d distinct names" % (len(rows), len(unique)), file=sys.stderr)
    genera = sorted({p["genus"] for p in map(parse, unique) if p["epithets"]})
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(genus_rows, genera))  # one call per genus, cached for every name in it
        results = dict(zip(unique, pool.map(resolve, unique)))
    data = fetch_data({data_id(r) for r in results.values()} - {None},
                      ("dist", "form", "vern", "host") if args.full else ("dist",))
    for res in results.values():
        res["data"] = data.get(data_id(res))

    blank = {"matchType": "", "normalizedName": "", "taxonomicStatus": None, "record": None, "accepted": None,
             "data": None, "warnings": [], "candidates": [], "suggestions": []}
    cols = list(to_columns(blank, args.full))
    out_rows, counts_match, counts_status = [], {}, {}
    for r, n in zip(rows, names):
        values = to_columns(results.get(n, blank), args.full)
        padded = list(r) + [""] * (len(header) - len(r))
        out_rows.append(padded + [values[c] for c in cols])
        if n:
            res = results[n]
            counts_match[res["matchType"]] = counts_match.get(res["matchType"], 0) + 1
            st = res["taxonomicStatus"] or "-"
            counts_status[st] = counts_status.get(st, 0) + 1

    out = args.output or "%s_faunaBR%s" % os.path.splitext(args.file)
    write_table(out, list(header) + cols, out_rows, fmt)
    print("written: %s" % out, file=sys.stderr)
    print("matchType: %s" % json.dumps(counts_match, sort_keys=True), file=sys.stderr)
    print("taxonomicStatus: %s" % json.dumps(counts_status, sort_keys=True), file=sys.stderr)


# --------------------------------------------------------------------------- output

def emit(obj, fmt):
    if fmt == "json":
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
        return
    if "species" in obj:
        cols = ["scientificName", "taxonRank", "taxonomicStatus", "acceptedNameUsage", "stateProvince"]
        print("%s %s - %d %s" % (obj["family"] or "", obj["genus"] or "", obj["count"], obj["countByRank"]))
        for w in obj["warnings"]:
            print("warning: " + w)
        for s in obj["species"]:
            print("  " + " | ".join(_cell(s.get(c)) for c in cols if c in s))
        return
    brief = ("taxonID", "scientificName", "family", "taxonRank", "acceptedNameUsage", "references")
    for k, v in obj.items():
        if v in (None, [], "", {}):
            continue
        if k in ("record", "accepted"):
            v = {f: v[f] for f in brief if v.get(f)}
        if isinstance(v, dict):
            for sk, sv in v.items():
                if sv not in (None, [], ""):
                    print("%-28s %s" % ("%s.%s" % (k, sk), _cell(sv)))
        else:
            print("%-28s %s" % (k, _cell(v)))


def _cell(v):
    if isinstance(v, list):
        return MULTI_SEP.join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in v)
    return "" if v is None else str(v)


# --------------------------------------------------------------------------- CLI

def build_parser():
    p = argparse.ArgumentParser(prog="fauna_br.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("name", help="look up one name (every block)")
    n.add_argument("name")
    n.add_argument("--format", choices=["json", "table"], default="json")

    v = sub.add_parser("validate", help="validate a CSV/TSV/XLSX list of names")
    v.add_argument("file")
    v.add_argument("--column", help="name column (default: auto-detect)")
    v.add_argument("--author-column", help="authorship column (default: auto-detect)")
    v.add_argument("--full", action="store_true", help="add the extra fn_* columns")
    v.add_argument("-o", "--output", help="output path (default: <file>_faunaBR.<ext>)")

    for name, helptext in (("family", "species of a family"), ("genus", "species of a genus")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument(name)
        if name == "genus":
            s.add_argument("--family", help="keep only the genus placed in this family (homonymous genera)")
        s.add_argument("--uf", help="state code, e.g. PR")
        s.add_argument("--domain", help='continental domain or river basin, e.g. "Mata Atlântica"')
        s.add_argument("--marine-domain", help='marine domain, e.g. "Sudeste brasileiro"')
        s.add_argument("--environment", choices=["epicontinental", "marinho"])
        s.add_argument("--endemic", action="store_true", help="endemic to Brazil only")
        s.add_argument("--life-form", help="life form, e.g. predador")
        s.add_argument("--habitat", help="habitat, e.g. cavernicola")
        s.add_argument("--status", choices=["accepted", "synonym", "all"], default="accepted")
        s.add_argument("--format", choices=["json", "table"], default="json")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "name":
            emit(lookup(args.name), args.format)
        elif args.cmd == "validate":
            validate(args)
        elif args.cmd == "family":
            emit(list_species(args, family=args.family), args.format)
        else:
            emit(list_species(args, family=args.family, genus=args.genus.strip().capitalize()), args.format)
    except UsageError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except ApiError as exc:
        print("error: Fauna do Brasil web service unavailable: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
