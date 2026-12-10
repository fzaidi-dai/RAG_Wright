"""OD-1: fetch the ontology derivation gold set (docs/specs/ontology-registry-derivation/plan.md).

Openly reusable EU sources, written under `tests/ontology_derivation/gold/`:

- the eProcurement Ontology (ePO) at a pinned release, its core, notice and access modules (EUPL 1.2);
- the CPV (Common Procurement Vocabulary) division 45, construction work, as SKOS, from the Publications Office's
  SPARQL endpoint (Regulation (EC) No 213/2008; reuse under Commission Decision 2011/833/EU);
- a fixed set of English construction contract notices from TED (Tenders Electronic Daily), through its anonymous
  Search API (reuse under Commission Decision 2011/833/EU).
- the official eForms-to-ePO mapping's one-hop rows (a business term mapped straight onto one ePO property),
  `OP-TED/ted-rdf-mapping-eforms` at a pinned commit (EUPL 1.2): candidate same-concept pairs for the matcher, which
  a person labels in `matcher_labels.csv` (never written here). With them, every business term's English
  description from the eForms SDK at a pinned tag (CC BY 4.0).

    uv run python scripts/fetch_ontology_derivation_gold.py --select   # choose the notices once, write the manifest
    uv run python scripts/fetch_ontology_derivation_gold.py            # fetch exactly what the manifest names

The manifest pins every source and the sha256 of every file written, so a re-fetch is checked byte for byte.
"""

from __future__ import annotations

import csv
import io
import re
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import httpx

GOLD = Path(__file__).resolve().parents[1] / "tests" / "ontology_derivation" / "gold"
MANIFEST = GOLD / "manifest.json"

EPO_RELEASE = "v5.2.0"
EPO_MODULES = ("ePO_core", "eNotice", "eAccess")
EPO_URL = "https://raw.githubusercontent.com/OP-TED/ePO/{tag}/implementation/{m}/owl_ontology/{f}.ttl"

MAPPING_COMMIT = "97670fdcabcd705eae8bc6df36bafd28c2acc2aa"
MAPPING_PACKAGE = "package_eforms_sdk1.13_epo4.0"
SDK_TAG = "1.13.0"
SDK_TERMS_URL = "https://raw.githubusercontent.com/OP-TED/eForms-SDK/{tag}/translations/business-term_en.xml"
MAPPING_URL = ("https://raw.githubusercontent.com/OP-TED/ted-rdf-mapping-eforms/{commit}/mappings/{package}/"
               "transformation/conceptual_mappings.xlsx")

SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"
CPV_DIVISION = "45"
CPV_QUERY = """PREFIX skos:<http://www.w3.org/2004/02/skos/core#>
CONSTRUCT { ?c a skos:Concept ; skos:inScheme <http://data.europa.eu/cpv/cpv> ; skos:prefLabel ?l ;
              skos:notation ?n ; skos:broader ?b . }
WHERE { ?c skos:inScheme <http://data.europa.eu/cpv/cpv> ; skos:prefLabel ?l .
        FILTER(STRSTARTS(STR(?c), "http://data.europa.eu/cpv/cpv/%s") && lang(?l) = "en")
        OPTIONAL { ?c skos:notation ?n } OPTIONAL { ?c skos:broader ?b } }""" % CPV_DIVISION

TED_SEARCH = "https://api.ted.europa.eu/v3/notices/search"
TED_COUNTRIES = ("IRL", "MLT")
TED_WINDOW = ("20240101", "20251231")
TED_GROUPS = ("45100000", "45200000", "45300000", "45400000", "45500000")  # site prep, works, installation,
PER_GROUP = 12                                                              # completion, plant hire
TED_FIELDS = ["publication-number", "publication-date", "buyer-country", "classification-cpv",
              "contract-nature-main-proc", "BT-21-Procedure", "BT-24-Procedure", "BT-21-Lot", "BT-24-Lot",
              "selection-criterion-description-lot", "award-criterion-name-lot", "award-criterion-description-lot",
              "additional-information-lot"]


def log(message: str) -> None:
    print(message, flush=True)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _search(client: httpx.Client, query: str, limit: int) -> list[dict]:
    """One Search API page; a 429 is waited out (Retry-After, else a growing pause) up to five times."""
    body = {"query": query, "fields": TED_FIELDS, "limit": limit}
    reply = client.post(TED_SEARCH, json=body)
    for attempt in range(1, 6):
        if reply.status_code != 429:
            break
        pause = float(reply.headers.get("retry-after") or 10 * attempt)
        log(f"[ted] rate limited; waiting {pause:.0f}s")
        time.sleep(pause)
        reply = client.post(TED_SEARCH, json=body)
    reply.raise_for_status()
    return reply.json()["notices"]


def _english(notice: dict) -> dict:
    """The notice's English text only; a notice with no English description is not usable."""
    def eng(value):
        return value.get("eng") if isinstance(value, dict) else value
    kept = {key: eng(value) for key, value in notice.items() if key != "links"}
    return {key: value for key, value in kept.items() if value not in (None, [], "")}


def select(client: httpx.Client) -> list[str]:
    """Choose PER_GROUP English contract notices per CPV group, once; the manifest records the choice."""
    chosen: list[str] = []
    countries = " ".join(TED_COUNTRIES)
    for i, group in enumerate(TED_GROUPS, 1):
        query = (f"classification-cpv={group} AND buyer-country IN ({countries}) AND notice-type=cn-standard "
                 f"AND publication-date>={TED_WINDOW[0]} AND publication-date<={TED_WINDOW[1]}")
        picked = [n["publication-number"] for n in _search(client, query, limit=50)
                  if (_english(n).get("BT-24-Procedure") or _english(n).get("BT-24-Lot"))
                  and n["publication-number"] not in chosen][:PER_GROUP]
        log(f"[select] {i}/{len(TED_GROUPS)} CPV {group}: {len(picked)} notices")
        chosen += picked
    return chosen


def _business_terms(xml: bytes) -> bytes:
    """Every business term's English name and description (eForms SDK, CC BY 4.0), as CSV."""
    import xml.etree.ElementTree as ET

    entries = {e.get("key"): (e.text or "").strip() for e in ET.fromstring(xml).iter("entry")}
    ids = sorted({k.rsplit("|", 1)[1] for k in entries if k.startswith("business-term|")})
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["bt_id", "name", "description"])
    writer.writerows((i, entries.get(f"business-term|name|{i}", ""), entries.get(f"business-term|description|{i}", ""))
                     for i in ids)
    return out.getvalue().encode()


def _one_hop_pairs(workbook: bytes) -> bytes:
    """The mapping rows that put a business term straight onto one ePO property (`?this epo:X ?value .`), as CSV."""
    import openpyxl

    rows = list(openpyxl.load_workbook(io.BytesIO(workbook), read_only=True)["Rules"].iter_rows(values_only=True))
    header = rows[0]
    name, bt, path = header.index("Name"), header.index("BT ID"), header.index("Property Path")
    pairs = set()
    for row in rows[1:]:
        hop = re.fullmatch(r"\?this epo:(\w+) \?value \.", str(row[path] or "").strip())
        if row[name] and hop:
            pairs.add((str(row[bt] or ""), str(row[name]).strip(), hop.group(1)))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["bt_id", "business_term", "epo_property"])
    writer.writerows(sorted(pairs))
    return out.getvalue().encode()


def fetch(client: httpx.Client, notices: list[str]) -> dict[str, str]:
    """Write every gold file; returns each file's sha256, keyed by its path under GOLD."""
    GOLD.mkdir(parents=True, exist_ok=True)
    written: dict[str, bytes] = {}
    epo_files = [(m, f) for m in EPO_MODULES for f in (m, f"{m}_restrictions")]  # classes; domains and ranges
    for i, (module, name) in enumerate(epo_files, 1):
        reply = client.get(EPO_URL.format(tag=EPO_RELEASE, m=module, f=name))
        reply.raise_for_status()
        written[f"epo/{name}.ttl"] = reply.content
        log(f"[epo] {i}/{len(epo_files)} {name} ({len(reply.content):,} bytes)")
    reply = client.get(SPARQL, params={"query": CPV_QUERY}, headers={"Accept": "text/turtle"})
    reply.raise_for_status()
    written[f"cpv/cpv_{CPV_DIVISION}.ttl"] = reply.content
    log(f"[cpv] 1/1 division {CPV_DIVISION} ({len(reply.content):,} bytes)")
    by_number: dict[str, dict] = {}
    for start in range(0, len(notices), 20):
        batch = notices[start:start + 20]
        for notice in _search(client, f"publication-number IN ({' '.join(batch)})", limit=len(batch)):
            by_number[notice["publication-number"]] = _english(notice)
        log(f"[ted] {len(by_number)}/{len(notices)} notices")
    reply = client.get(MAPPING_URL.format(commit=MAPPING_COMMIT, package=MAPPING_PACKAGE))
    reply.raise_for_status()
    written["matcher/mapping_pairs.csv"] = _one_hop_pairs(reply.content)
    log(f"[mapping] 1/1 {MAPPING_PACKAGE} ({len(reply.content):,} bytes)")
    reply = client.get(SDK_TERMS_URL.format(tag=SDK_TAG))
    reply.raise_for_status()
    written["matcher/business_terms.csv"] = _business_terms(reply.content)
    log(f"[sdk] 1/1 eForms SDK {SDK_TAG} business terms ({len(reply.content):,} bytes)")
    lines = [json.dumps(by_number[number], ensure_ascii=False, sort_keys=True) for number in notices]
    written["ted/notices.jsonl"] = ("\n".join(lines) + "\n").encode()
    for path, data in written.items():
        (GOLD / path).parent.mkdir(parents=True, exist_ok=True)
        (GOLD / path).write_bytes(data)
    return {path: _sha(data) for path, data in sorted(written.items())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--select", action="store_true", help="choose the TED notices and write a new manifest")
    args = parser.parse_args()
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        if args.select:
            notices = select(client)
            files = fetch(client, notices)
            MANIFEST.write_text(json.dumps({
                "epo_release": EPO_RELEASE, "epo_modules": list(EPO_MODULES), "cpv_division": CPV_DIVISION,
                "ted": {"countries": list(TED_COUNTRIES), "window": list(TED_WINDOW), "groups": list(TED_GROUPS),
                        "per_group": PER_GROUP, "notices": notices},
                "sha256": files}, indent=2) + "\n")
            log(f"[done] {len(notices)} notices, {len(files)} files; manifest written")
            return
        manifest = json.loads(MANIFEST.read_text())
        files = fetch(client, manifest["ted"]["notices"])
    drift = {path for path, digest in files.items() if manifest["sha256"].get(path) != digest}
    log(f"[done] {len(files)} files; " + ("identical to the manifest" if not drift else f"CHANGED: {sorted(drift)}"))
    sys.exit(1 if drift else 0)


if __name__ == "__main__":
    main()
