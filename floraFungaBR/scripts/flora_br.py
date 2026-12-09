#!/usr/bin/env python3
"""flora_br.py - query and validate names against the Flora e Funga do Brasil web service.

Web service: https://servicos.jbrj.gov.br/v2/flora/ (JBRJ, no authentication).
Standard library only; reading/writing .xlsx needs the optional `openpyxl`.

Subcommands:
  name "<name>"            single lookup, every block the API returns
  validate <file>          batch CSV/TSV/XLSX validation, writes an annotated copy
  family <family> [filters] species of a family
  genus <genus> [filters]   species of a genus

Exit codes: 0 done (not_found rows are results, not failures);
            1 network/API error after retries; 2 usage or input error.
"""
import argparse
import csv
import difflib
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

BASE = "https://servicos.jbrj.gov.br/v2/flora/"
USER_AGENT = "floraFungaBR-skill/1.0 (+https://github.com/edalcin/biodiversityDataSkills)"
TIMEOUT = 180
RETRIES = 3
WORKERS = 4
CONFIRM_ABOVE = 300
SUGGEST_N = 3
SUGGEST_CUTOFF = 0.85
MULTI_SEP = " | "

STATUS_MAP = {"NOME_ACEITO": "accepted", "SINONIMO": "synonym", "": "unresolved", None: "unresolved"}
RANK_MARKERS = {
    "subsp.": "subsp.", "subsp": "subsp.", "ssp.": "subsp.", "ssp": "subsp.", "sub.": "subsp.",
    "var.": "var.", "var": "var.",
    "f.": "f.", "fo.": "f.", "forma": "f.", "form.": "f.",
    "subvar.": "subvar.", "subf.": "subf.",
}
AUTHOR_PARTICLES = {"de", "da", "do", "dos", "das", "van", "von", "der", "den", "ex", "et", "in",
                    "la", "le", "du", "y", "e", "f.", "fil.", "&"}
TRADITIONAL_FAMILIES = {"leguminosae", "compositae", "gramineae", "palmae", "cruciferae",
                        "umbelliferae", "labiatae", "guttiferae"}
NAME_HEADERS = ["scientificname", "scientific_name", "nome_cientifico", "nome cientifico",
                "species", "especie", "taxon", "nome"]
AUTHOR_HEADERS = ["scientificnameauthorship", "autor", "author"]


class ApiError(Exception):
    """Network or API failure after retries (exit 1)."""


class UsageError(Exception):
    """Bad usage or unreadable input (exit 2)."""


# --------------------------------------------------------------------------- HTTP

@lru_cache(maxsize=None)
def _get(path):
    """GET BASE+path, return parsed JSON. Cached per run: repeated names cost one call."""
    url = BASE + path
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    delay = 1.0
    for attempt in range(1, RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 405:  # the service answers 405, not 404, to an unknown path
                raise UsageError("API path not recognised (HTTP 405): " + url)
            if exc.code < 500 or attempt == RETRIES:
                raise ApiError("HTTP %s for %s" % (exc.code, url))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            if attempt == RETRIES:
                raise ApiError("%s for %s" % (exc, url))
        time.sleep(delay)
        delay *= 2
    raise ApiError("unreachable: " + url)


def _q(text):
    return urllib.parse.quote(text, safe="")


def api_taxon(name):
    return _get("taxon/" + _q(name)) or []


def api_url(name, wildcard=False):
    return _get("url/" + _q(name) + ("%25" if wildcard else "")) or []


def api_genera(family):
    return _get("genus/" + _q(family)) or []


def api_family_species(family):
    return _get("species/" + _q(family)) or []


def api_genus_species(genus):
    return _get("species/genus/" + _q(genus)) or []


def api_families():
    return _get("families") or []


# --------------------------------------------------------------------------- names

def strip_accents(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize(raw):
    """Clean an input name: whitespace, SQL wildcards, hybrid sign, rank markers, case.

    Authorship tokens are left untouched."""
    text = (raw or "").replace("%", " ").replace("_", " ").replace("/", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    # hybrid sign: "x sinensis" / "× sinensis" / "X Butyagrus" -> "×sinensis" / "×Butyagrus"
    text = re.sub(r"(^|\s)[x×X]\s+(?=[A-Za-z])", lambda m: m.group(1) + "×", text)
    tokens = text.split(" ")
    out = []
    for i, tok in enumerate(tokens):
        low = tok.lower()
        if i >= 2 and low in RANK_MARKERS and i + 1 < len(tokens) and _is_epithet(tokens[i + 1]):
            out.append(RANK_MARKERS[low])
        elif i == 0:
            out.append(_cap_genus(tok))
        elif i == 1 and _looks_epithet_ci(tok):
            out.append(tok.lower())
        else:
            out.append(tok)
    return " ".join(out)


def _cap_genus(tok):
    if tok.startswith("×"):
        return "×" + tok[1:2].upper() + tok[2:].lower()
    return tok[:1].upper() + tok[1:].lower()


def _looks_epithet_ci(tok):
    """Second token shaped like an epithet in any case: letters only (authors carry dots or parentheses)."""
    return bool(re.fullmatch(r"×?[A-Za-zÀ-ÿ-]+", tok))


def _is_epithet(tok):
    return bool(re.fullmatch(r"×?[a-zà-ÿ][a-zà-ÿ-]*", tok)) and tok not in AUTHOR_PARTICLES


def parse(name):
    """Split a (normalised) name into (canonical name, authorship)."""
    tokens = name.split()
    if not tokens:
        return "", ""
    canon = [tokens[0]]
    author = []
    i = 1
    if len(tokens) > 1 and _is_epithet(tokens[1]):
        canon.append(tokens[1])
        i = 2
    while i < len(tokens):
        tok = tokens[i]
        if tok in RANK_MARKERS.values() and i + 1 < len(tokens) and _is_epithet(tokens[i + 1]) \
                and len(canon) >= 2:
            canon += [tok, tokens[i + 1]]
            i += 2
            continue
        author.append(tok)
        i += 1
    return " ".join(canon), " ".join(author)


def canonical_of(scientificname):
    return parse(scientificname or "")[0]


def _norm_author(text):
    text = strip_accents(text or "").lower().replace("&", " et ")
    return re.sub(r"[^a-z]", "", text)


def author_matches(given, stored):
    g, s = _norm_author(given), _norm_author(stored)
    if not g:
        return True
    return g == s or s.endswith(g) or g.endswith(s) or (("ex" + g) in s)


def is_family_word(word):
    low = word.lower()
    return low.endswith("aceae") or low in TRADITIONAL_FAMILIES


# --------------------------------------------------------------------------- record data

def summarize(item):
    """Flatten the blocks of one /taxon item into plain values."""
    dist = item.get("distribuition") or []
    endemism, domains, states, means = [], [], [], []
    for d in dist:
        loc = (d.get("locationid") or "").replace("BR-", "")
        _add(states, loc)
        _add(means, d.get("establishmentmeans"))
        rem = d.get("occurrenceremarks") or {}
        if isinstance(rem, dict):
            _add(endemism, rem.get("endemism"))
            for dom in rem.get("phytogeographicDomain") or []:
                _add(domains, dom)
    prof = item.get("specie_profile") or {}
    if not isinstance(prof, dict):
        prof = {}
    vern = []
    for v in item.get("vernacular_name") or []:
        label = v.get("vernacularname")
        if label:
            loc = v.get("locality_vernacularname")
            _add(vern, label + (" (%s)" % loc if loc else ""))
    return {
        "endemism": endemism,
        "phytogeographicDomain": domains,
        "stateProvince": sorted(states),
        "establishmentMeans": means,
        "lifeForm": _as_list(prof.get("lifeForm")),
        "habitat": _as_list(prof.get("habitat")),
        "vegetationType": _as_list(prof.get("vegetationType")),
        "vernacularName": vern,
        "references": [r.get("reference") for r in item.get("reference") or [] if r.get("reference")],
        "relationships": [
            {"relationship": r.get("relationshipofresource"), "scientificName": r.get("scientificname"),
             "taxonID": r.get("relatedresourceid")}
            for r in item.get("resource_relationship") or []
        ],
        "vouchers": item.get("voucher") or [],
    }


def _add(lst, value):
    if value and value not in lst:
        lst.append(value)


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _taxon(item):
    """API items come nested ({"taxon": {...}}) or flat; return the taxon dict."""
    return item.get("taxon", item) if isinstance(item, dict) else {}


# --------------------------------------------------------------------------- matching

def resolve(raw):
    """Resolve one input name. Returns a result dict (see references/output.md)."""
    normalized = normalize(raw)
    canonical, authorship = parse(normalized)
    res = {
        "input": raw, "normalizedName": normalized, "canonicalName": canonical, "authorship": authorship,
        "matchType": "not_found", "rank": None, "taxonomicStatus": None, "taxonomicStatusRaw": None,
        "record": None, "accepted": None, "dataFrom": None, "data": None,
        "warnings": [], "candidates": [], "suggestions": [],
    }
    if not canonical:
        return res
    if " " not in canonical:
        return _resolve_one_word(res, canonical, authorship)

    items = [it for it in api_taxon(canonical) if canonical_of(_taxon(it).get("scientificname")) == canonical]
    if "×" in canonical:
        # The checklist can hold the same taxon spelt with and without the hybrid sign
        # (Citrus ×sinensis, a synonym, and Citrus sinensis, accepted). A user who typed
        # "x" may mean either, so both spellings compete like homonyms.
        plain = canonical.replace("×", "")
        variants = [it for it in api_taxon(plain) if canonical_of(_taxon(it).get("scientificname")) == plain]
        if variants:
            res["warnings"].append("hybrid_spelling_variant")
            items += variants
    if items:
        return _resolve_items(res, items, authorship)

    # fallback 1: name known to the name system but absent from the checklist view
    rows = [r for r in api_url(canonical) if canonical_of(r.get("scientificname")) == canonical]
    if authorship and len(rows) > 1:
        rows = [r for r in rows if author_matches(authorship, _author_from_name(r.get("scientificname"), canonical))] or rows
    if rows:
        r = rows[0]
        res.update(matchType="outside_checklist",
                   record={"taxonid": r.get("taxonid"), "scientificname": r.get("scientificname"),
                           "references": r.get("references")})
        return res

    # fallback 2: close spellings from the Flora itself, never applied automatically
    res["suggestions"] = suggest(canonical)
    if res["suggestions"]:
        res["matchType"] = "suggestion"
    return res


def _author_from_name(scientificname, canonical):
    return parse(scientificname or "")[1]


def _resolve_items(res, items, authorship):
    if authorship:
        matching = [it for it in items if author_matches(authorship, _taxon(it).get("scientificnameauthorship"))]
        if matching:
            items = matching
        else:
            res["warnings"].append("author_mismatch")
    if len(items) > 1:
        keys = {_accepted_key(_taxon(it)) for it in items}
        if len(keys) > 1:
            res["matchType"] = "ambiguous"
            res["candidates"] = [_candidate(_taxon(it)) for it in items]
            return res
        res["warnings"].append("homonyms_converge")
        items = sorted(items, key=lambda it: _taxon(it).get("taxonomicstatus") != "NOME_ACEITO")
    item = items[0]
    t = _taxon(item)
    res.update(matchType="exact", record=t, rank=t.get("taxonrank"),
               taxonomicStatusRaw=t.get("taxonomicstatus"),
               taxonomicStatus=STATUS_MAP.get(t.get("taxonomicstatus"), "unresolved"))
    if res["taxonomicStatus"] == "synonym":
        acc = follow_accepted(t)
        if acc is None:
            res["warnings"].append("accepted_unresolved")
        else:
            res["accepted"] = _taxon(acc)
            res["data"] = summarize(acc)
            res["dataFrom"] = "accepted"
    else:
        res["data"] = summarize(item)
        res["dataFrom"] = "self"
    return res


def _accepted_key(t):
    status = t.get("taxonomicstatus")
    if status == "NOME_ACEITO":
        return t.get("taxonid")
    if status == "SINONIMO" and t.get("acceptednameusageid"):
        return t.get("acceptednameusageid")
    return "unresolved:%s" % t.get("taxonid")


def _candidate(t):
    return {"taxonID": t.get("taxonid"), "scientificName": t.get("scientificname"),
            "authorship": t.get("scientificnameauthorship"),
            "taxonomicStatus": STATUS_MAP.get(t.get("taxonomicstatus"), "unresolved"),
            "acceptedNameUsage": t.get("acceptednameusage"),
            "acceptedNameUsageID": t.get("acceptednameusageid"),
            "references": t.get("references")}


def follow_accepted(t):
    """Follow a synonym to its accepted record once; None when that fails."""
    acc_id, acc_name = t.get("acceptednameusageid"), t.get("acceptednameusage")
    if not acc_id or not acc_name:
        return None
    canon = canonical_of(acc_name)
    for it in api_taxon(canon):
        at = _taxon(it)
        if at.get("taxonid") == acc_id:
            return it if at.get("taxonomicstatus") == "NOME_ACEITO" else None
    return None


def _resolve_one_word(res, word, authorship):
    if is_family_word(word):
        res["rank"] = "FAMILIA"
        if api_genera(word):
            res["matchType"] = "exact"
            res["record"] = {"family": word}
        else:
            res["suggestions"] = difflib.get_close_matches(word, api_families(), SUGGEST_N, SUGGEST_CUTOFF)
            res["matchType"] = "suggestion" if res["suggestions"] else "not_found"
        return res
    res["rank"] = "GENERO"
    rows = [r for r in api_url(word) if canonical_of(r.get("scientificname")) == word]
    if rows:
        r = rows[0]
        res.update(matchType="exact", record={"taxonid": r.get("taxonid"), "scientificname": r.get("scientificname"),
                                              "references": r.get("references")})
        if authorship and not author_matches(authorship, parse(r.get("scientificname") or "")[1]):
            res["warnings"].append("author_mismatch")
        return res
    pool = {canonical_of(r.get("scientificname")).split(" ")[0] for r in api_url(word[:3], wildcard=True)}
    res["suggestions"] = difflib.get_close_matches(word, sorted(p for p in pool if p), SUGGEST_N, SUGGEST_CUTOFF)
    res["matchType"] = "suggestion" if res["suggestions"] else "not_found"
    return res


def suggest(canonical):
    genus = canonical.split(" ")[0]
    pool = api_url(genus, wildcard=True)
    if not pool:
        pool = api_url(genus.lstrip("×")[:3], wildcard=True)
    names = sorted({canonical_of(r.get("scientificname")) for r in pool} - {""})
    return difflib.get_close_matches(canonical, names, SUGGEST_N, SUGGEST_CUTOFF)


# --------------------------------------------------------------------------- family / genus

def list_species(family=None, genus=None, args=None):
    warnings = []
    rows = None
    if genus and not family:
        family = find_family(genus)
        if not family:
            warnings.append("family_not_found_slow_genus_endpoint")
            print("warning: family of %s not found; using the slow /species/genus endpoint "
                  "(about 0.25 s per species)" % genus, file=sys.stderr)
            rows = [_taxon(it) for it in api_genus_species(genus)]
    if rows is None:
        rows = api_family_species(family)
        if not rows:
            raise UsageError("family not found or empty: %s" % family)
        if genus:
            rows = [r for r in rows if (r.get("genus") or "").lstrip("×").lower() == genus.lstrip("×").lower()]
    rows = [r for r in rows if _status_ok(r, args.status)]

    needs_detail = any([args.uf, args.domain, args.endemic, args.life_form])
    out = []
    if needs_detail:
        accepted = [r for r in rows if r.get("taxonomicstatus") == "NOME_ACEITO"]
        if len(accepted) < len(rows):
            warnings.append("distribution_filters_apply_to_accepted_names_only")
        _confirm(len(accepted), args.yes)
        details = _fetch_details(accepted)
        for r in accepted:
            data = details.get(r.get("taxonid"))
            if data and _passes(data, args):
                out.append(_species_row(r, data))
    else:
        out = [_species_row(r, None) for r in rows]
    return {"family": family, "genus": genus, "filters": _filters(args), "count": len(out),
            "warnings": warnings, "species": out}


def find_family(genus):
    for r in api_url(genus + " ", wildcard=True)[:5]:
        canon = canonical_of(r.get("scientificname"))
        if " " not in canon:
            continue
        for it in api_taxon(canon):
            fam = _taxon(it).get("family")
            if fam:
                return fam
    return None


def _status_ok(row, wanted):
    status = STATUS_MAP.get(row.get("taxonomicstatus"), "unresolved")
    return wanted == "all" or status == wanted


def _confirm(n, yes):
    if n <= CONFIRM_ABOVE or yes:
        return
    secs = n * 0.3 / WORKERS
    msg = "%d species need one call each (about %d s). Re-run with --yes to proceed." % (n, secs)
    if sys.stdin.isatty():
        try:
            ans = input(msg.replace("Re-run with --yes to proceed.", "Proceed? [y/N] "))
        except EOFError:
            ans = ""
        if ans.strip().lower() in ("y", "s", "yes", "sim"):
            return
    raise UsageError(msg)


def _fetch_details(rows):
    total = len(rows)
    done = [0]
    lock = threading.Lock()
    start = time.time()

    def one(r):
        canon = canonical_of(r.get("scientificname"))
        found = None
        for it in api_taxon(canon):
            if _taxon(it).get("taxonid") == r.get("taxonid"):
                found = summarize(it)
                break
        with lock:
            done[0] += 1
            if done[0] % 25 == 0 or done[0] == total:
                eta = (time.time() - start) / done[0] * (total - done[0])
                print("  %d/%d species fetched, ~%ds left" % (done[0], total, eta), file=sys.stderr)
        return r.get("taxonid"), found

    with ThreadPoolExecutor(WORKERS) as pool:
        return dict(pool.map(one, rows))


def _fold(text):
    return strip_accents(text or "").lower()


def _passes(data, args):
    if args.uf and args.uf.upper() not in data["stateProvince"]:
        return False
    if args.domain and not any(_fold(args.domain) in _fold(d) for d in data["phytogeographicDomain"]):
        return False
    if args.endemic and not any(_fold(e) == "endemica" for e in data["endemism"]):
        return False
    if args.life_form and not any(_fold(args.life_form) in _fold(l) for l in data["lifeForm"]):
        return False
    return True


def _species_row(r, data):
    row = {"taxonID": r.get("taxonid"), "scientificName": r.get("scientificname"),
           "taxonRank": r.get("taxonrank"), "genus": r.get("genus"),
           "taxonomicStatus": STATUS_MAP.get(r.get("taxonomicstatus"), "unresolved"),
           "acceptedNameUsage": r.get("acceptednameusage"), "references": r.get("references")}
    if data:
        for k in ("endemism", "phytogeographicDomain", "stateProvince", "lifeForm"):
            row[k] = data[k]
    return row


def _filters(args):
    return {k: v for k, v in {"uf": args.uf, "domain": args.domain, "endemic": args.endemic or None,
                              "lifeForm": args.life_form, "status": args.status}.items() if v}


# --------------------------------------------------------------------------- batch

BASE_COLS = ["fb_normalizedName", "fb_matchType", "fb_taxonID", "fb_scientificName", "fb_taxonomicStatus",
             "fb_taxonomicStatusRaw", "fb_acceptedNameUsage", "fb_acceptedNameUsageID", "fb_family",
             "fb_endemism", "fb_phytogeographicDomain", "fb_stateProvince", "fb_warnings",
             "fb_suggestions", "fb_references"]
FULL_COLS = ["fb_nomenclaturalStatus", "fb_establishmentMeans", "fb_lifeForm", "fb_habitat",
             "fb_vegetationType", "fb_vernacularName", "fb_higherClassification", "fb_namePublishedIn"]


def to_columns(res, full):
    rec = res.get("record") or {}
    acc = res.get("accepted") or {}
    data = res.get("data") or {}
    j = lambda vals: MULTI_SEP.join(str(v) for v in vals or [])
    suggestions = res["suggestions"] or [
        "%s [%s%s]" % (c["scientificName"], c["taxonomicStatus"],
                       " -> " + c["acceptedNameUsage"] if c.get("acceptedNameUsage") else "")
        for c in res["candidates"]]
    cols = {
        "fb_normalizedName": res["normalizedName"],
        "fb_matchType": res["matchType"],
        "fb_taxonID": rec.get("taxonid", ""),
        "fb_scientificName": rec.get("scientificname", ""),
        "fb_taxonomicStatus": res["taxonomicStatus"] or "",
        "fb_taxonomicStatusRaw": res["taxonomicStatusRaw"] if res["taxonomicStatusRaw"] is not None else "",
        "fb_acceptedNameUsage": rec.get("acceptednameusage") or "",
        "fb_acceptedNameUsageID": rec.get("acceptednameusageid") or "",
        "fb_family": rec.get("family") or acc.get("family") or "",
        "fb_endemism": j(data.get("endemism")),
        "fb_phytogeographicDomain": j(data.get("phytogeographicDomain")),
        "fb_stateProvince": j(data.get("stateProvince")),
        "fb_warnings": ";".join(res["warnings"]),
        "fb_suggestions": j(suggestions),
        "fb_references": rec.get("references") or "",
    }
    if full:
        src = acc or rec
        cols.update({
            "fb_nomenclaturalStatus": rec.get("nomenclaturalstatus") or "",
            "fb_establishmentMeans": j(data.get("establishmentMeans")),
            "fb_lifeForm": j(data.get("lifeForm")),
            "fb_habitat": j(data.get("habitat")),
            "fb_vegetationType": j(data.get("vegetationType")),
            "fb_vernacularName": j(data.get("vernacularName")),
            "fb_higherClassification": src.get("higherclassification") or "",
            "fb_namePublishedIn": (rec.get("namepublishedin") or "").strip(),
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
            raise UsageError("reading .xlsx needs openpyxl: pip install -r floraFungaBR/requirements.txt")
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
    rows = list(csv.reader(text.splitlines(), delimiter=delim))
    if not rows:
        raise UsageError("empty file: %s" % path)
    return rows[0], rows[1:], (ext, delim)


def write_table(path, header, rows, fmt):
    if os.path.splitext(path)[1].lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            raise UsageError("writing .xlsx needs openpyxl: pip install -r floraFungaBR/requirements.txt")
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
    folded = [_fold(h).strip().replace("-", "_") for h in header]
    if explicit:
        target = _fold(explicit).strip().replace("-", "_")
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
    with ThreadPoolExecutor(WORKERS) as pool:
        results = dict(zip(unique, pool.map(resolve, unique)))

    cols = BASE_COLS + (FULL_COLS if args.full else [])
    empty = {c: "" for c in cols}
    out_rows = []
    counts_match, counts_status = {}, {}
    for r, n in zip(rows, names):
        res = results.get(n)
        values = to_columns(res, args.full) if res else dict(empty, fb_matchType="not_found" if n else "")
        out_rows.append(list(r) + [values[c] for c in cols])
        if res:
            counts_match[res["matchType"]] = counts_match.get(res["matchType"], 0) + 1
            st = res["taxonomicStatus"] or "-"
            counts_status[st] = counts_status.get(st, 0) + 1

    out = args.output or _default_output(args.file)
    write_table(out, list(header) + cols, out_rows, fmt)
    print("written: %s" % out, file=sys.stderr)
    print("matchType: %s" % json.dumps(counts_match, sort_keys=True), file=sys.stderr)
    print("taxonomicStatus: %s" % json.dumps(counts_status, sort_keys=True), file=sys.stderr)
    return {"output": out, "rows": len(rows), "distinctNames": len(unique),
            "matchType": counts_match, "taxonomicStatus": counts_status}


def _default_output(path):
    stem, ext = os.path.splitext(path)
    return "%s_floraFungaBR%s" % (stem, ext)


# --------------------------------------------------------------------------- output

def emit(obj, fmt):
    if fmt == "json":
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
        return
    if "species" in obj:
        cols = ["scientificName", "taxonomicStatus", "acceptedNameUsage", "stateProvince", "endemism"]
        print("%s %s - %d species" % (obj.get("family") or "", obj.get("genus") or "", obj["count"]))
        for s in obj["species"]:
            print("  " + " | ".join(_cell(s.get(c)) for c in cols if c in s))
        return
    brief = ("taxonid", "scientificname", "family", "taxonrank", "acceptednameusage", "references")
    for k, v in obj.items():
        if v in (None, [], "", {}):
            continue
        if k in ("record", "accepted"):
            v = {f: v.get(f) for f in brief if v.get(f)}
        if isinstance(v, dict):
            for sk, sv in v.items():
                if sv not in (None, [], ""):
                    print("%-20s %s" % ("%s.%s" % (k, sk), _cell(sv)))
        else:
            print("%-20s %s" % (k, _cell(v)))


def _cell(v):
    if isinstance(v, list):
        return MULTI_SEP.join(str(x) if not isinstance(x, dict) else json.dumps(x, ensure_ascii=False) for x in v)
    return "" if v is None else str(v)


# --------------------------------------------------------------------------- CLI

def build_parser():
    p = argparse.ArgumentParser(prog="flora_br.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("name", help="look up one name (every block)")
    n.add_argument("name")
    n.add_argument("--slow-genus", action="store_true",
                   help="for a genus, also fetch its full /taxon record (slow: ~0.25 s per species)")
    n.add_argument("--format", choices=["json", "table"], default="json")

    v = sub.add_parser("validate", help="validate a CSV/TSV/XLSX list of names")
    v.add_argument("file")
    v.add_argument("--column", help="name column (default: auto-detect)")
    v.add_argument("--author-column", help="authorship column (default: auto-detect)")
    v.add_argument("--full", action="store_true", help="add the extra fb_* columns")
    v.add_argument("-o", "--output", help="output path (default: <file>_floraFungaBR.<ext>)")

    for name, helptext in (("family", "species of a family"), ("genus", "species of a genus")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument(name)
        if name == "genus":
            s.add_argument("--family", help="family of the genus (skips the family lookup)")
        s.add_argument("--uf", help="state code, e.g. PR")
        s.add_argument("--domain", help='phytogeographic domain, e.g. "Mata Atlântica"')
        s.add_argument("--endemic", action="store_true", help="endemic to Brazil only")
        s.add_argument("--life-form", help="life form, e.g. Árvore")
        s.add_argument("--status", choices=["accepted", "synonym", "unresolved", "all"], default="accepted")
        s.add_argument("--yes", action="store_true", help=f"proceed above {CONFIRM_ABOVE} species without asking")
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
            res = resolve(args.name)
            if args.slow_genus and res.get("rank") == "GENERO" and res["matchType"] == "exact":
                print("warning: fetching every species of the genus; this is slow", file=sys.stderr)
                items = [it for it in api_taxon(res["canonicalName"])
                         if canonical_of(_taxon(it).get("scientificname")) == res["canonicalName"]]
                if items:
                    res = _resolve_items(dict(res, warnings=[]), items, res["authorship"])
            emit(res, args.format)
        elif args.cmd == "validate":
            validate(args)
        elif args.cmd == "family":
            emit(list_species(family=args.family, args=args), args.format)
        elif args.cmd == "genus":
            emit(list_species(family=args.family, genus=normalize(args.genus), args=args), args.format)
    except UsageError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except ApiError as exc:
        print("error: Flora e Funga web service unavailable: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
