#!/usr/bin/env python3
"""Fetch open and forthcoming Horizon Europe topics from the EU Funding & Tenders
Portal (SEDIA search API) and write a compact horizon.json for The Funding Radar.

Standard library only, so it runs on GitHub Actions without installing anything.
"""
import json
import re
import sys
import time
import urllib.request
import uuid
from datetime import date, datetime, timezone
from html import unescape
from pathlib import Path

API = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
HORIZON = "43108390"
STATUS = {"31094501": "forthcoming", "31094502": "open"}
PAGE = 100
OUT = Path(__file__).resolve().parent.parent / "horizon.json"

QUERY = {"bool": {"must": [
    {"terms": {"type": ["1", "2", "8"]}},
    {"terms": {"status": list(STATUS)}},
    {"term": {"programmePeriod": "2021 - 2027"}},
    {"terms": {"frameworkProgramme": [HORIZON]}},
]}}

# Fields of Horizon Europe, read from the topic identifier (2021-25 and 2026-27 naming).
ID_AREAS = [
    (r"-CL1-|-HLTH-", "health"),
    (r"-CL2-|-NEB-", "society"),
    (r"-CL3-", "security"),
    (r"-CL4-|-RAISE-|-DIGITAL-", "digital"),
    (r"-CL5-|-CID-|-ENERGY-", "climate"),
    (r"-CL6-|-NATURE-", "food"),
    (r"-MISS-", "missions"),
    (r"-WIDERA-", "widening"),
    (r"-EIC-|-EIE-|^EIC-", "eic"),
    (r"(^|-)ERC-", "erc"),
    (r"MSCA", "msca"),
    (r"-INFRA-", "infra"),
    (r"-JU-|-JTI-", "partnership"),
    (r"EURATOM", "euratom"),
]

# Extra fields read from the words in the topic, so cross-cutting topics show up in every field they touch.
TEXT_AREAS = [
    (r"\bhealth|disease|patient|clinical|medic", "health"),
    (r"\bcultur|heritage|democra|educat|social|migra|inclusi|citizen|gender|youth|neighbourhood|economic", "society"),
    (r"\bsecurity|crime|disaster|border|cyber", "security"),
    (r"\bdigital|\bAI\b|artificial intelligence|data\b|robot|quantum|semiconductor|space\b|software", "digital"),
    (r"\bclimate|energy|mobility|transport|batter|hydrogen|renovat|decarboni|emission", "climate"),
    (r"\bfood|agri|farm|soil|biodivers|forest|ocean|marine|water|bio-based|circular|ecosystem|nature", "food"),
]

# Items that are not open calls for the public (EIT partner business plans, cancelled topics).
SKIP = re.compile(r"-KIC-IBA|MOC-IBA|CANCELLED", re.I)


def form(fields):
    """Build a multipart/form-data body with JSON parts, as the portal does."""
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="blob"\r\n'
            f"Content-Type: application/json\r\n\r\n{json.dumps(value)}\r\n"
        )
    parts.append(f"--{boundary}--\r\n")
    return "".join(parts).encode(), f"multipart/form-data; boundary={boundary}"


def fetch_page(n):
    body, ctype = form({
        "query": QUERY,
        "languages": ["en"],
        "sort": {"order": "ASC", "field": "deadlineDate"},
    })
    url = f"{API}?apiKey=SEDIA&text=***&pageSize={PAGE}&pageNumber={n}"
    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype, "User-Agent": "thefundingradar-bot"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except Exception as e:  # network hiccup: wait and retry
            if attempt == 3:
                raise
            print(f"page {n} failed ({e}), retrying", file=sys.stderr)
            time.sleep(10 * (attempt + 1))


def first(m, key, default=""):
    v = m.get(key) or []
    return v[0] if v else default


def text(html, limit):
    t = re.sub(r"<[^>]+>", " ", unescape(html or ""))
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^Expected Outcome:\s*", "", t)
    return t[:limit].rsplit(" ", 1)[0] + "…" if len(t) > limit else t


def day(s):
    return s[:10] if s else ""


def topic(res):
    m = res.get("metadata", {})
    ident = first(m, "identifier")
    if not ident:
        return None
    status = STATUS.get(first(m, "status"), "")
    deadlines = sorted({day(d) for d in m.get("deadlineDate", []) if d})
    today = date.today().isoformat()
    if deadlines and deadlines[-1] < today:
        return None

    if SKIP.search(ident) or "cancelled" in first(m, "title").lower():
        return None

    areas = []
    for pat, name in ID_AREAS:
        if re.search(pat, ident) and name not in areas:
            areas.append(name)
    words = " ".join([first(m, "title"), first(m, "destinationDescription"), text(first(m, "descriptionByte"), 1500)])
    for pat, name in TEXT_AREAS:
        if re.search(pat, words, re.I) and name not in areas:
            areas.append(name)
    if not areas:
        areas = ["other"]

    # budget per project and number of grants, when the portal gives them
    lo = hi = grants = None
    try:
        bo = json.loads(first(m, "budgetOverview", "{}"))
        for rows in bo.get("budgetTopicActionMap", {}).values():
            for row in rows:
                if ident in row.get("action", ""):
                    lo, hi, grants = row.get("minContribution"), row.get("maxContribution"), row.get("expectedGrants")
    except Exception:
        pass

    conditions = first(m, "topicConditions")
    restricted = bool(re.search(r"22\(5\)|22\(6\)|restricted to|limited to legal entities established in Member States", conditions))

    toa = first(m, "typesOfAction").replace("HORIZON", "").strip()
    short_toa = ""
    for k, v in [("Research and Innovation", "RIA"), ("Innovation Action", "IA"), ("Coordination and Support", "CSA"),
                 ("Programme Cofund", "COFUND"), ("Marie", "MSCA"), ("ERC", "ERC"), ("EIC", "EIC"), ("Pre-commercial", "PCP"),
                 ("Public Procurement of Innovative", "PPI"), ("Lump Sum", "LS")]:
        if k.lower() in toa.lower():
            short_toa = v
            break

    return {
        "id": ident,
        "t": first(m, "title"),
        "c": first(m, "callIdentifier"),
        "a": areas,
        "s": status,
        "o": day(first(m, "startDate")),
        "d": deadlines,
        "two": first(m, "deadlineModel") == "two-stage",
        "toa": short_toa or toa,
        "dest": text(first(m, "destinationDescription"), 140),
        "x": text(first(m, "descriptionByte"), 420),
        "k": sorted(set(m.get("tags", []) + m.get("crossCuttingPriorities", []))),
        "min": lo, "max": hi, "n": grants,
        "r": restricted,
        "u": first(m, "url") or f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{ident}",
    }


def main():
    first_page = fetch_page(1)
    total = first_page.get("totalResults", 0)
    pages = (total + PAGE - 1) // PAGE
    results = list(first_page.get("results", []))
    for n in range(2, pages + 1):
        time.sleep(1)
        results += fetch_page(n).get("results", [])

    topics = {}
    for r in results:
        t = topic(r)
        if t:
            topics[t["id"]] = t  # de-duplicate
    items = sorted(topics.values(), key=lambda t: (t["d"][0] if t["d"] else "9999", t["id"]))

    if len(items) < 50:  # something went wrong upstream: keep the old file
        sys.exit(f"Only {len(items)} topics returned; not overwriting horizon.json")

    data = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source": "EU Funding & Tenders Portal (SEDIA search API)",
        "count": len(items),
        "topics": items,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {len(items)} topics to {OUT}")


if __name__ == "__main__":
    main()
