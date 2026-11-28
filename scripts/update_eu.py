#!/usr/bin/env python3
"""Fetch ALL open and forthcoming calls from the EU Funding & Tenders Portal (SEDIA search API):
every programme's topics plus open calls run by EU-funded projects (cascade funding, incl. EIT).
Writes eu.json (everything) and horizon.json (Horizon Europe topics only, older format).
Standard library only, so it runs on GitHub Actions without installing anything.
"""
import hashlib
import json
import re
import sys
import time
import urllib.request
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from html import unescape
from pathlib import Path

API = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
STATUS = {"31094501": "forthcoming", "31094502": "open"}
PAGE = 100
ROOT = Path(__file__).resolve().parent.parent
TODAY = date.today().isoformat()

QUERY = {"bool": {"must": [
    {"terms": {"type": ["1", "2", "8"]}},
    {"terms": {"status": list(STATUS)}},
]}}

PROGRAMMES = {
    "HORIZON": "Horizon Europe", "ERC": "Horizon Europe", "DIGITAL": "Digital Europe", "ERASMUS": "Erasmus+",
    "CREA": "Creative Europe", "CERV": "CERV (Citizens, Equality, Rights and Values)", "EU4H": "EU4Health",
    "SMP": "Single Market Programme", "LIFE": "LIFE (environment and climate)", "ESC": "European Solidarity Corps",
    "EDF": "European Defence Fund", "EURATOM": "Euratom", "JUST": "Justice Programme", "ISF": "Internal Security Fund",
    "EMFAF": "European Maritime, Fisheries and Aquaculture Fund", "I3": "Interregional Innovation Investments",
    "JTM": "Just Transition Mechanism", "CEF": "Connecting Europe Facility", "EUBA": "EU Bioeconomy / other EU action",
    "EuropeAid": "EU external action (EuropeAid)", "PPPA": "Pilot projects and preparatory actions", "SOCPL": "Social prerogative",
    "IMREG": "Migration (AMIF)", "IMCAP": "Migration (AMIF)", "HUMA": "Humanitarian aid", "NDICI": "Global Europe (NDICI)",
    "ED": "European Parliament / other", "UCPM": "Union Civil Protection Mechanism", "PERI": "Pericles (euro protection)",
    "INNOVFUND": "Innovation Fund", "RFCS": "Research Fund for Coal and Steel", "AGRIP": "Agricultural promotion",
}

# Can organisations in Albania (AL) and Kosovo (XK) take part? yes / partly / check / no, with a short note.
ELIG = {
    "HORIZON": ("yes", "Albania and Kosovo are associated to Horizon Europe."),
    "ERC": ("yes", "Albania and Kosovo are associated to Horizon Europe."),
    "DIGITAL": ("yes", "Albania and Kosovo are associated to Digital Europe (cybersecurity topics have extra limits)."),
    "CERV": ("yes", "Albania and Kosovo take part in CERV; check the strand's country list."),
    "SMP": ("partly", "Albania and Kosovo take part in parts of the Single Market Programme; check the call."),
    "ERASMUS": ("partly", "Albania and Kosovo can join some Erasmus+ actions, often as partners; check the eligible countries."),
    "CREA": ("yes", "Albania takes part fully; Kosovo in the Culture strand only."),
    "ESC": ("check", "Western Balkan organisations can join some Solidarity Corps actions; check the call."),
    "EU4H": ("no", "Albania and Kosovo are not associated to EU4Health; only possible where the call allows it."),
    "LIFE": ("no", "Albania and Kosovo are not yet associated to LIFE; only exceptional participation."),
    "EDF": ("no", "Defence Fund: EU Member States and Norway only."),
    "EURATOM": ("check", "Check whether the call is open to Albania and Kosovo."),
    "EuropeAid": ("yes", "Call for this country; check the eligible applicants."),
}
DEFAULT_ELIG = ("check", "Check in the call documents whether Albania and Kosovo can take part.")
CASCADE_ELIG = ("check", "Open call run by an EU-funded project: the project sets who can apply. Check the call page.")

ID_AREAS = [
    (r"-CL1-|-HLTH-|^EU4H", "health"),
    (r"-CL2-|-NEB-|^CERV|^CREA|^ERASMUS|^ESC|^JUST", "society"),
    (r"-CL3-|^ISF|^EDF", "security"),
    (r"-CL4-|-RAISE-|^DIGITAL", "digital"),
    (r"-CL5-|-CID-|^LIFE.*-CET|^CEF", "climate"),
    (r"-CL6-|-NATURE-|^LIFE|^EMFAF", "food"),
    (r"-MISS-", "missions"),
    (r"-WIDERA-", "widening"),
    (r"-EIC-|-EIE-|^EIC-|^SMP", "eic"),
    (r"(^|-)ERC-", "erc"),
    (r"MSCA", "msca"),
    (r"-INFRA-", "infra"),
    (r"-EIT-", "eit"),
    (r"-JU-|-JTI-", "partnership"),
]
TEXT_AREAS = [
    (r"\bhealth|disease|patient|clinical|medic", "health"),
    (r"\bcultur|heritage|democra|educat|social|migra|inclusi|citizen|gender|youth|neighbourhood|economic|creative|media", "society"),
    (r"\bsecurity|crime|disaster|border|cyber", "security"),
    (r"\bdigital|\bAI\b|artificial intelligence|data\b|robot|quantum|semiconductor|chips|space\b|software", "digital"),
    (r"\bclimate|energy|mobility|transport|batter|hydrogen|renovat|decarboni|emission", "climate"),
    (r"\bfood|agri|farm|soil|biodivers|forest|ocean|marine|water|bio-based|circular|ecosystem|nature", "food"),
    (r"\bstart-?up|scale-?up|SMEs?\b|entrepreneur|accelerat|incubat|venture", "eic"),
]
SKIP = re.compile(r"CANCELLED", re.I)

# Calls clearly limited to one country or to other world regions (so not open to Albania / Kosovo)
COUNTRIES = ("Austria|Belgium|Bulgaria|Croatia|Cyprus|Czechia|Czech Republic|Denmark|Estonia|Finland|France|Germany|Greece|Hungary|"
             "Ireland|Italy|Latvia|Lithuania|Luxembourg|Malta|Netherlands|Poland|Portugal|Romania|Slovakia|Slovenia|Spain|Sweden|"
             "Norway|Iceland|Ukraine|Moldova|Georgia|Armenia|Türkiye|Turkey|Serbia|Montenegro|North Macedonia|Bosnia")
ADJ = ("Austrian|Belgian|Bulgarian|Croatian|Cypriot|Czech|Danish|Estonian|Finnish|French|German|Greek|Hungarian|Irish|Italian|"
       "Latvian|Lithuanian|Maltese|Dutch|Polish|Portuguese|Romanian|Slovak|Slovenian|Spanish|Swedish|Norwegian|Ukrainian|Serbian")
LOCAL = re.compile(rf"(registered|established|based|located) in ({COUNTRIES})\b|\b({ADJ})( and ({ADJ}))? (companies|SMEs|start-?ups|enterprises|seas|cybersecurity|organisations|organizations|CSOs|SCOs|NGOs|municipalities|regions)", re.I)
OTHER_REGION = re.compile(r"in (Neighbou?rhood East|South(ern)? Mediterranean|Sub-Saharan Africa|Latin America|Asia|Pacific|Central Asia)", re.I)


def form(fields):
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{n}"; filename="blob"\r\n'
             f"Content-Type: application/json\r\n\r\n{json.dumps(v)}\r\n" for n, v in fields.items()]
    parts.append(f"--{boundary}--\r\n")
    return "".join(parts).encode(), f"multipart/form-data; boundary={boundary}"


def fetch_page(n):
    body, ctype = form({"query": QUERY, "languages": ["en"], "sort": {"order": "ASC", "field": "deadlineDate"}})
    req = urllib.request.Request(f"{API}?apiKey=SEDIA&text=***&pageSize={PAGE}&pageNumber={n}", data=body,
                                 headers={"Content-Type": ctype, "User-Agent": "thefundingradar-bot"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except Exception as e:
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


def short_toa(toa):
    for k, v in [("Research and Innovation", "RIA"), ("Innovation Action", "IA"), ("Coordination and Support", "CSA"),
                 ("Programme Cofund", "COFUND"), ("Marie", "MSCA"), ("ERC", "ERC"), ("EIC", "EIC"), ("Pre-commercial", "PCP"),
                 ("Public Procurement of Innovative", "PPI"), ("Operating Grant", "OG"), ("Framework Partnership", "FPA"),
                 ("Simple Grant", "Grant"), ("Lump Sum", "Grant"), ("Action Grant", "Grant"), ("Project Grant", "Grant")]:
        if k.lower() in toa.lower():
            return v
    return toa.replace("HORIZON", "").strip()[:40]


def areas_for(ident, words):
    out = []
    for pat, name in ID_AREAS:
        if re.search(pat, ident) and name not in out:
            out.append(name)
    for pat, name in TEXT_AREAS:
        if re.search(pat, words, re.I) and name not in out:
            out.append(name)
    return out or ["other"]


def build(res):
    # map framework programme id -> programme code, learned from the topics themselves
    fp_codes = defaultdict(Counter)
    for r in res:
        m = r.get("metadata", {})
        if first(m, "type") in ("1", "2"):
            code = first(m, "identifier").split("-")[0].split("/")[0]
            if code:
                fp_codes[first(m, "frameworkProgramme")][code] += 1
    fp_code = {fp: c.most_common(1)[0][0] for fp, c in fp_codes.items()}

    items = {}
    for r in res:
        m = r.get("metadata", {})
        typ = first(m, "type")
        status = STATUS.get(first(m, "status"), "")
        deadlines = sorted({day(d) for d in m.get("deadlineDate", []) if d})
        if deadlines and deadlines[-1] < TODAY:
            continue  # the portal sometimes keeps old calls marked "open"
        ident = first(m, "identifier")
        cascade = typ == "8"
        url = first(m, "url") or r.get("url", "")

        if cascade:
            title = first(m, "caName") or r.get("summary", "") or first(m, "title")
            project = first(m, "projectAcronym")
            code = fp_code.get(first(m, "frameworkProgramme"), ident.split("-")[0])
            num = re.sub(r"\D", "", url.split("topicDetails/")[-1].split("competitive-calls-cs/")[-1]) or first(m, "ccm2Id")
            key = "CS-" + num + "-" + hashlib.md5(title.strip().lower().encode()).hexdigest()[:6]
            desc = text(first(m, "description"), 420)
            words = " ".join([title, project, desc, first(m, "projectName")])
            areas = areas_for(ident, words)
            is_eit = "EIT" in project.upper() or "-EIT-" in ident
            if is_eit and "eit" not in areas:
                areas.insert(0, "eit")
            budget = first(m, "budget")
            el, eln = CASCADE_ELIG
            mloc = LOCAL.search(title + " " + desc[:400])
            if mloc:
                el, eln = "no", "Limited to organisations in one country: " + mloc.group(0) + "."
            elif re.search(r"[őűčšžłąęřěůťňźżćńşğăâîșŐŰČŠŽŁĄĘŘĚŮŤŇŹŻĆŃŞĞĂÂÎȘ]", title):
                el, eln = "no", "Call published in a national language; likely limited to one country."
            rec = {
                "id": key, "t": title.strip(), "c": ident, "p": code, "cs": True, "pr": project,
                "a": areas, "s": status or "open", "o": day(first(m, "startDate")), "d": deadlines, "two": False,
                "toa": "Open call", "dest": text(first(m, "projectName"), 140), "x": desc, "k": [],
                "min": None, "max": None, "n": None, "bud": int(float(budget)) if budget and budget.replace(".", "").isdigit() else None,
                "r": False, "el": el, "eln": eln, "u": url,
            }
            items[key] = rec
            continue

        if not ident or SKIP.search(ident) or "cancelled" in first(m, "title").lower():
            continue
        code = ident.split("-")[0].split("/")[0]
        if code.startswith("EuropeAid"):
            code = "EuropeAid"
            country = ident.rsplit("/", 1)[-1]
            if country not in ("AL", "XK", "Multi"):
                continue  # external action calls for other countries
        if re.search(r"-KIC-IBA|MOC-IBA", ident):
            continue  # EIT partner business plans (the EIT open calls come in as project calls)
        title = first(m, "title")
        words = " ".join([title, first(m, "destinationDescription"), first(m, "callTitle")])
        conditions = first(m, "topicConditions")
        restricted = bool(re.search(r"22\(5\)|22\(6\)|12\(5\)|12\(6\)|restricted to|limited to legal entities established in Member States", conditions))
        el, eln = ELIG.get(code, DEFAULT_ELIG)
        if code == "CREA" and "MEDIA" in ident:
            el, eln = "partly", "MEDIA strand: open to Albania, not to Kosovo."
        if code == "EuropeAid" and ident.endswith("/Multi"):
            el, eln = "check", "Multi-country external action call; check whether Albania or Kosovo is included."
        if OTHER_REGION.search(title):
            el, eln = "no", "This call is for another world region."
        if code == "DIGITAL" and re.search(r"CYBER|ECCC", ident):
            el, eln = "check", "Cybersecurity topic: participation of associated countries may be limited."
        lo = hi = grants = None
        try:
            bo = json.loads(first(m, "budgetOverview", "{}"))
            for rows in bo.get("budgetTopicActionMap", {}).values():
                for row in rows:
                    if ident in row.get("action", ""):
                        lo, hi, grants = row.get("minContribution"), row.get("maxContribution"), row.get("expectedGrants")
        except Exception:
            pass
        items[ident] = {
            "id": ident, "t": title, "c": first(m, "callIdentifier"), "p": code, "cs": False, "pr": "",
            "a": areas_for(ident, words), "s": status, "o": day(first(m, "startDate")), "d": deadlines,
            "two": first(m, "deadlineModel") == "two-stage", "toa": short_toa(first(m, "typesOfAction")),
            "dest": text(first(m, "destinationDescription") or first(m, "callTitle"), 140),
            "x": text(first(m, "descriptionByte"), 420), "k": sorted(set(m.get("tags", []) + m.get("crossCuttingPriorities", []))),
            "min": lo, "max": hi, "n": grants, "bud": None, "r": restricted, "el": el, "eln": eln,
            "u": url or f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{ident}",
        }
    return sorted(items.values(), key=lambda t: (t["d"][0] if t["d"] else "9999", t["id"]))


def main():
    first_page = fetch_page(1)
    total = first_page.get("totalResults", 0)
    results = list(first_page.get("results", []))
    for n in range(2, (total + PAGE - 1) // PAGE + 1):
        time.sleep(1)
        results += fetch_page(n).get("results", [])
    items = build(results)
    if len(items) < 200:
        sys.exit(f"Only {len(items)} calls returned; not overwriting the data files")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    counts = Counter(t["p"] for t in items)
    (ROOT / "eu.json").write_text(json.dumps({
        "updated": now, "source": "EU Funding & Tenders Portal (SEDIA search API)", "count": len(items),
        "programmes": {k: PROGRAMMES.get(k, k) for k in counts}, "topics": items,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    horizon = [t for t in items if t["p"] in ("HORIZON", "ERC") and not t["cs"]]
    (ROOT / "horizon.json").write_text(json.dumps({
        "updated": now, "source": "EU Funding & Tenders Portal (SEDIA search API)", "count": len(horizon), "topics": horizon,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {len(items)} calls to eu.json ({dict(counts.most_common())}); {len(horizon)} Horizon topics to horizon.json")


if __name__ == "__main__":
    main()
