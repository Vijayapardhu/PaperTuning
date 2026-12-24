# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import html
import os
import random
import re
import threading
import time
import xml.etree.ElementTree as ET
import datetime
from typing import Dict, List, Optional

import requests
from thefuzz import fuzz  # type: ignore

from utils.llm_env import load_env_file

cur_dir = os.path.dirname(os.path.realpath(__file__))
load_env_file(os.path.join(cur_dir, "../.env"))
S2_API_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
print(f"Semantic Scholar API key: {'Set' if S2_API_KEY else 'Not Set'}")

# --- CONFIG ---

S2_SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
ARXIV_API_URL = "https://export.arxiv.org/api/query"
CROSSREF_WORKS_URL = "https://api.crossref.org/works"
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
PUBMED_ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
PUBMED_ESSEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
IEEE_SEARCH_URL = "https://ieeexploreapi.ieee.org/api/v1/search"
IEEE_API_KEY = os.environ.get("IEEE_API_KEY", "")

# Minimum spacing between calls per source. arXiv's terms require no more
# than 1 request / 3 s over a SINGLE connection (globally, across threads):
# _arxiv_request therefore serializes all arXiv calls through one lock with
# >= 3.5 s between request starts, a descriptive User-Agent, and exponential
# backoff on 429/503 (see _arxiv_request).
S2_MIN_INTERVAL = float(os.environ.get("S2_MIN_INTERVAL", "1.0"))
ARXIV_MIN_INTERVAL = float(os.environ.get("ARXIV_MIN_INTERVAL", "3.5"))
CROSSREF_MIN_INTERVAL = float(os.environ.get("CROSSREF_MIN_INTERVAL", "1.0"))
OPENALEX_MIN_INTERVAL = float(os.environ.get("OPENALEX_MIN_INTERVAL", "0.5"))
PUBMED_MIN_INTERVAL = float(os.environ.get("PUBMED_MIN_INTERVAL", "0.34"))
IEEE_MIN_INTERVAL = float(os.environ.get("IEEE_MIN_INTERVAL", "1.0"))

# Optional contact email puts Crossref calls in the faster "polite pool".
CONTACT_EMAIL = (
    os.environ.get("CROSSREF_MAILTO") or os.environ.get("CONTACT_EMAIL") or ""
).strip()

MATCH_THRESHOLD = 70
_ALL_SOURCES = ("s2", "arxiv", "crossref", "openalex", "pubmed", "ieee")
# Sources disabled by SCHOLAR_DISABLE_SOURCES (comma-separated env). IEEE
# Xplore is off by default: its API key/endpoint currently returns HTTP 596
# for every query, so each candidate burned a throttle + backoff + retry
# (~11 s) for zero records. Set SCHOLAR_DISABLE_SOURCES="" to re-enable all.
_DISABLED_SOURCES = {
    s.strip()
    for s in os.environ.get("SCHOLAR_DISABLE_SOURCES", "ieee").split(",")
    if s.strip()
}
DEFAULT_SOURCES = tuple(s for s in _ALL_SOURCES if s not in _DISABLED_SOURCES)
SOURCE_NAMES = {
    "s2": "Semantic Scholar",
    "arxiv": "arXiv",
    "crossref": "Crossref",
    "openalex": "OpenAlex",
    "pubmed": "PubMed",
    "ieee": "IEEE Xplore",
}

# --- RATE LIMITING ---

_RATE_LOCK = threading.Lock()
_LAST_CALL_AT: Dict[str, float] = {}


def _throttle(source: str, min_interval: float):
    """Block until ``min_interval`` seconds have passed since the last call."""
    with _RATE_LOCK:
        now = time.time()
        wait = min_interval - (now - _LAST_CALL_AT.get(source, 0.0))
        if wait > 0:
            time.sleep(wait)
        _LAST_CALL_AT[source] = time.time()


# --- SHARED HELPERS ---


def _is_date_valid(p_date, p_year, cutoff_str) -> bool:
    if not cutoff_str:
        return True
    try:
        c_year, c_month = map(int, str(cutoff_str).split("-")[:2])
        cutoff_dt = datetime.datetime(c_year, c_month, 1)
        if p_date:
            try:
                p_dt = datetime.datetime.strptime(str(p_date)[:10], "%Y-%m-%d")
                return p_dt < cutoff_dt
            except ValueError:
                pass
        if p_year:
            p_year = int(p_year)
            if p_year < c_year:
                return True
            if p_year == c_year and c_month > 1:
                return True
            return False
        return True
    except Exception:
        return True


def _match_score(query: str, cand_title: str, cand_year, year_hint) -> int:
    if not cand_title:
        return 0
    q = query.lower().strip()
    t = cand_title.lower().strip()
    score = max(fuzz.ratio(q, t), fuzz.token_sort_ratio(q, t))
    # A candidate that merely contains the query as a prefix ("X: an analysis
    # of ...") is not the paper we asked for.
    if len(t) > 1.6 * len(q):
        score -= 20
    if year_hint and cand_year:
        try:
            if int(cand_year) == int(year_hint):
                score += 10
        except (TypeError, ValueError):
            pass
    return score


def _empty_record(source: str) -> Dict:
    return {
        "source": source,
        "sources": [source],
        "title": "",
        "authors": [],
        "venue": "",
        "year": None,
        "abstract": "",
        "citation_count": 0,
        "journal": None,
        "volume": None,
        "pages": None,
        "publication_date": None,
        "doi": None,
        "arxiv_id": None,
        "url": None,
        "match_score": 0,
    }


def _clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(text))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _year_from_date(date_str: Optional[str]) -> Optional[int]:
    if not date_str:
        return None
    m = re.match(r"(\d{4})", str(date_str))
    return int(m.group(1)) if m else None


def _record_is_valid(record: Dict, cutoff_date: Optional[str]) -> bool:
    return _is_date_valid(
        record.get("publication_date"), record.get("year"), cutoff_date
    )


# --- SEMANTIC SCHOLAR ---


def s2_title_search(
    title_query: str, year_hint: int = None, cutoff_date: str = None
) -> Optional[Dict]:
    headers = {"X-API-KEY": S2_API_KEY} if S2_API_KEY else {}

    try:
        _throttle("s2", S2_MIN_INTERVAL)
        rsp = requests.get(
            S2_SEARCH_URL,
            headers=headers,
            params={
                "query": title_query,
                "limit": 3,
                "fields": "title,authors,venue,year,abstract,citationCount,journal,publicationDate,externalIds",
            },
            timeout=10,
        )
        if rsp.status_code != 200:
            return None
        results = rsp.json().get("data", [])
        if not results:
            return None

        best_match = None
        highest_ratio = 0

        for r in results:
            if not r.get("title"):
                continue
            if not _is_date_valid(r.get("publicationDate"), r.get("year"), cutoff_date):
                continue

            ratio = fuzz.ratio(title_query.lower(), r["title"].lower())
            if year_hint and r.get("year") == year_hint:
                ratio += 10

            if ratio > highest_ratio:
                highest_ratio = ratio
                best_match = r

        if highest_ratio > MATCH_THRESHOLD:
            return best_match
        return None
    except Exception as e:
        print(f"      ⚠️ S2 Error for '{title_query}': {e}")
        return None


def _s2_to_record(s2_data: Dict, query: str = "", year_hint=None) -> Dict:
    rec = _empty_record("s2")
    rec["title"] = _clean_text(s2_data.get("title"))
    rec["authors"] = [
        a.get("name", "") for a in (s2_data.get("authors") or []) if a.get("name")
    ]
    rec["venue"] = s2_data.get("venue") or ""
    rec["year"] = s2_data.get("year")
    rec["abstract"] = _clean_text(s2_data.get("abstract"))
    rec["citation_count"] = s2_data.get("citationCount") or 0
    journal = s2_data.get("journal") or {}
    rec["journal"] = journal.get("name")
    rec["volume"] = journal.get("volume")
    rec["pages"] = journal.get("pages")
    rec["publication_date"] = s2_data.get("publicationDate")
    ext_ids = s2_data.get("externalIds") or {}
    rec["doi"] = ext_ids.get("DOI")
    rec["arxiv_id"] = ext_ids.get("ArXiv")
    if rec["arxiv_id"]:
        rec["url"] = f"https://arxiv.org/abs/{rec['arxiv_id']}"
    rec["match_score"] = _match_score(
        query, rec["title"], rec["year"], year_hint
    )
    return rec


# --- ARXIV ---

_ARXIV_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
    "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
}


def _arxiv_build_query(query: str) -> str:
    """Turn a free-text focus into an arXiv boolean query over title/abstract."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]+", query) if len(w) > 2]
    if not words:
        return f'all:"{query.strip()}"'
    if len(words) == 1:
        return f"all:{words[0]}"
    return " AND ".join(f"all:{w}" for w in words[:6])


def _arxiv_user_agent() -> str:
    mailto = CONTACT_EMAIL or "paper-orchestra@localhost"
    return f"paper-orchestra/1.0 (mailto:{mailto})"


# arXiv API etiquette (https://info.arxiv.org/help/api/user-manual.html):
# no more than 1 request every 3 seconds, over a single connection, from all
# threads/processes combined. _ARXIV_LOCK serializes every arXiv request
# (we hold it across the HTTP call, not just the spacing), request starts are
# spaced >= ARXIV_MIN_INTERVAL apart (+ jitter), and 429/503 responses retry
# with exponential backoff honouring Retry-After.
#
# Circuit breaker: arXiv also throttles globally by server load / shared IP,
# so even perfectly polite clients can see long 429/timeout streaks. After
# _ARXIV_FAILURE_THRESHOLD consecutive failures arXiv is disabled for
# _ARXIV_COOLDOWN_SECONDS (other sources keep enriching in the meantime),
# then one probe request is allowed through again.
_ARXIV_LOCK = threading.Lock()
_ARXIV_LAST_CALL_AT = 0.0
_ARXIV_MAX_ATTEMPTS = 4
# arXiv holds long-poll connections open while a query runs; a 30s read timeout
# aborted otherwise-successful requests. Connect has its own short deadline so a
# dead endpoint fails fast, and a timeout is retried once before giving up.
_ARXIV_CONNECT_TIMEOUT = 10.0
_ARXIV_TIMEOUT_SECONDS = float(os.environ.get("ARXIV_TIMEOUT_SECONDS", "60"))
_ARXIV_TIMEOUT_ATTEMPTS = 2
_ARXIV_FAILURE_STREAK = 0
_ARXIV_DISABLED_UNTIL = 0.0
_ARXIV_FAILURE_THRESHOLD = 3
_ARXIV_COOLDOWN_SECONDS = 300.0


def _arxiv_note_failure() -> None:
    global _ARXIV_FAILURE_STREAK, _ARXIV_DISABLED_UNTIL
    _ARXIV_FAILURE_STREAK += 1
    if _ARXIV_FAILURE_STREAK >= _ARXIV_FAILURE_THRESHOLD:
        _ARXIV_DISABLED_UNTIL = time.time() + _ARXIV_COOLDOWN_SECONDS
        _ARXIV_FAILURE_STREAK = 0
        print(
            f"      ⚠️ arXiv disabled for {_ARXIV_COOLDOWN_SECONDS:.0f}s after "
            f"{_ARXIV_FAILURE_THRESHOLD} consecutive failures "
            "(rate-limited); other sources continue"
        )


def _arxiv_note_success() -> None:
    global _ARXIV_FAILURE_STREAK
    _ARXIV_FAILURE_STREAK = 0


def _arxiv_backoff_seconds(attempt: int, retry_after: Optional[str]) -> float:
    if retry_after:
        try:
            return min(float(retry_after), 60.0)
        except ValueError:
            pass
    return min(10.0 * (2 ** attempt), 60.0) + random.uniform(0, 1.0)


def _arxiv_request(params: Dict) -> Optional[ET.Element]:
    global _ARXIV_LAST_CALL_AT
    if time.time() < _ARXIV_DISABLED_UNTIL:
        return None
    with _ARXIV_LOCK:
        for attempt in range(_ARXIV_MAX_ATTEMPTS):
            wait = (
                _ARXIV_LAST_CALL_AT + ARXIV_MIN_INTERVAL + random.uniform(0, 0.5)
            ) - time.time()
            if wait > 0:
                time.sleep(wait)
            _ARXIV_LAST_CALL_AT = time.time()
            try:
                rsp = requests.get(
                    ARXIV_API_URL,
                    params=params,
                    headers={"User-Agent": _arxiv_user_agent()},
                    timeout=(_ARXIV_CONNECT_TIMEOUT, _ARXIV_TIMEOUT_SECONDS),
                )
            except Exception as e:
                if attempt + 1 >= _ARXIV_TIMEOUT_ATTEMPTS:
                    print(f"      ⚠️ arXiv Error: {e}")
                    _arxiv_note_failure()
                    return None
                backoff = 10.0 + random.uniform(0.0, 2.0)
                print(
                    f"      ⚠️ arXiv request failed ({e}); retrying in "
                    f"{backoff:.0f}s (attempt {attempt + 2}/{_ARXIV_TIMEOUT_ATTEMPTS}, "
                    f"{_ARXIV_TIMEOUT_SECONDS:.0f}s timeout)"
                )
                time.sleep(backoff)
                continue
            if rsp.status_code == 200:
                _arxiv_note_success()
                return ET.fromstring(rsp.content)
            if rsp.status_code in (429, 503) and attempt < _ARXIV_MAX_ATTEMPTS - 1:
                backoff = _arxiv_backoff_seconds(
                    attempt, rsp.headers.get("Retry-After")
                )
                print(
                    f"      ⚠️ arXiv HTTP {rsp.status_code}; backing off "
                    f"{backoff:.0f}s (attempt {attempt + 2}/{_ARXIV_MAX_ATTEMPTS})"
                )
                time.sleep(backoff)
                continue
            print(f"      ⚠️ arXiv HTTP {rsp.status_code}")
            _arxiv_note_failure()
            return None
    return None


def _arxiv_entry_to_record(entry: ET.Element, query: str, year_hint=None) -> Dict:
    def find_text(path: str) -> str:
        node = entry.find(path, _ARXIV_NS)
        return _clean_text(node.text) if node is not None and node.text else ""

    rec = _empty_record("arxiv")
    rec["title"] = find_text("atom:title")
    rec["authors"] = [
        _clean_text(a.findtext("atom:name", default="", namespaces=_ARXIV_NS))
        for a in entry.findall("atom:author", _ARXIV_NS)
    ]
    rec["authors"] = [a for a in rec["authors"] if a]
    rec["abstract"] = find_text("atom:summary")

    published = find_text("atom:published")
    rec["publication_date"] = published[:10] if published else None
    rec["year"] = _year_from_date(rec["publication_date"])

    raw_id = find_text("atom:id")
    rec["arxiv_id"] = re.sub(r"^https?://arxiv\.org/abs/", "", raw_id) or None
    rec["url"] = raw_id or None

    rec["doi"] = find_text("arxiv:doi") or None
    rec["journal"] = find_text("arxiv:journal_ref") or None
    rec["venue"] = "arXiv"
    rec["citation_count"] = 0
    rec["match_score"] = _match_score(
        query, rec["title"], rec["year"], year_hint
    )
    return rec


def arxiv_title_search(
    title_query: str,
    year_hint: int = None,
    cutoff_date: str = None,
    max_results: int = 5,
) -> Optional[Dict]:
    """Find a single paper on arXiv by title and return a normalized record."""
    root = _arxiv_request(
        {
            "search_query": f'ti:"{title_query.strip()}"',
            "start": 0,
            "max_results": max_results,
        }
    )
    if root is None:
        return None

    best, best_score = None, 0
    for entry in root.findall("atom:entry", _ARXIV_NS):
        rec = _arxiv_entry_to_record(entry, title_query, year_hint)
        if not rec["title"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] > best_score:
            best, best_score = rec, rec["match_score"]
    if best and best_score > MATCH_THRESHOLD:
        return best
    return None


def arxiv_search(
    query: str,
    max_results: int = 10,
    cutoff_date: str = None,
    min_score: int = 55,
) -> List[Dict]:
    """Free-text arXiv discovery. Returns normalized records sorted by match."""
    root = _arxiv_request(
        {
            "search_query": _arxiv_build_query(query),
            "start": 0,
            "max_results": max_results,
            "sortBy": "relevance",
        }
    )
    if root is None:
        return []

    records = []
    for entry in root.findall("atom:entry", _ARXIV_NS):
        rec = _arxiv_entry_to_record(entry, query)
        if not rec["title"] or not rec["abstract"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] >= min_score:
            records.append(rec)
    records.sort(key=lambda r: r["match_score"], reverse=True)
    return records


# --- CROSSREF ---


def _crossref_request(params: Dict) -> Optional[List[Dict]]:
    if CONTACT_EMAIL:
        params["mailto"] = CONTACT_EMAIL
    try:
        _throttle("crossref", CROSSREF_MIN_INTERVAL)
        rsp = requests.get(
            CROSSREF_WORKS_URL,
            params=params,
            headers={"User-Agent": f"paper-orchestra/1.0 (mailto:{CONTACT_EMAIL or 'unknown'})"},
            timeout=20,
        )
        if rsp.status_code != 200:
            print(f"      ⚠️ Crossref HTTP {rsp.status_code}")
            return None
        return rsp.json().get("message", {}).get("items", [])
    except Exception as e:
        print(f"      ⚠️ Crossref Error: {e}")
        return None


def _crossref_item_to_record(item: Dict, query: str, year_hint=None) -> Dict:
    rec = _empty_record("crossref")

    titles = item.get("title") or []
    rec["title"] = _clean_text(titles[0]) if titles else ""

    authors = []
    for a in item.get("author") or []:
        name = " ".join(
            part for part in [a.get("given"), a.get("family")] if part
        ) or a.get("name")
        if name:
            authors.append(_clean_text(name))
    rec["authors"] = authors

    containers = item.get("container-title") or []
    rec["venue"] = _clean_text(containers[0]) if containers else ""
    rec["journal"] = rec["venue"] or None

    issued = (item.get("issued") or {}).get("date-parts") or [[None]]
    parts = issued[0] if issued else [None]
    year = parts[0] if parts else None
    rec["year"] = year
    if year:
        month = parts[1] if len(parts) > 1 and parts[1] else 1
        day = parts[2] if len(parts) > 2 and parts[2] else 1
        rec["publication_date"] = f"{year:04d}-{month:02d}-{day:02d}"

    rec["abstract"] = _clean_text(item.get("abstract"))
    rec["citation_count"] = item.get("is-referenced-by-count") or 0
    rec["volume"] = item.get("volume")
    rec["pages"] = item.get("page")
    rec["doi"] = item.get("DOI")
    rec["url"] = item.get("URL") or (
        f"https://doi.org/{rec['doi']}" if rec["doi"] else None
    )
    rec["match_score"] = _match_score(query, rec["title"], rec["year"], year_hint)
    return rec


_CROSSREF_SELECT = (
    "DOI,title,author,container-title,volume,page,issued,abstract,"
    "is-referenced-by-count,URL,type"
)


def crossref_title_search(
    title_query: str,
    year_hint: int = None,
    cutoff_date: str = None,
    rows: int = 5,
) -> Optional[Dict]:
    """Find a single paper on Crossref by title and return a normalized record."""
    items = _crossref_request(
        {
            "query.bibliographic": title_query,
            "rows": rows,
            "select": _CROSSREF_SELECT,
            "filter": "type:journal-article,type:proceedings-article,type:posted-content",
        }
    )
    if items is None:
        # Fall back to an unfiltered query (some venues use other type labels).
        items = _crossref_request(
            {"query.bibliographic": title_query, "rows": rows, "select": _CROSSREF_SELECT}
        )
    if not items:
        return None

    best, best_score = None, 0
    for item in items:
        rec = _crossref_item_to_record(item, title_query, year_hint)
        if not rec["title"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] > best_score:
            best, best_score = rec, rec["match_score"]
    if best and best_score > MATCH_THRESHOLD:
        return best
    return None


def crossref_search(
    query: str,
    rows: int = 10,
    cutoff_date: str = None,
    min_score: int = 55,
) -> List[Dict]:
    """Free-text Crossref discovery. Returns normalized records."""
    items = _crossref_request(
        {
            "query.bibliographic": query,
            "rows": rows,
            "select": _CROSSREF_SELECT,
        }
    )
    if not items:
        return []

    records = []
    for item in items:
        rec = _crossref_item_to_record(item, query)
        if not rec["title"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] >= min_score:
            records.append(rec)
    records.sort(key=lambda r: r["match_score"], reverse=True)
    return records


# --- OPENALEX ---


def _openalex_to_record(item: Dict, query: str, year_hint=None) -> Dict:
    rec = _empty_record("openalex")
    rec["title"] = _clean_text(item.get("display_name") or "")

    authors = []
    for a in item.get("authorships") or []:
        name = (a.get("author") or {}).get("display_name")
        if name:
            authors.append(_clean_text(name))
    rec["authors"] = authors

    src = item.get("primary_location") or {}
    source = src.get("source") or {}
    rec["venue"] = _clean_text(source.get("display_name") or "")
    rec["journal"] = rec["venue"] or None

    year = item.get("publication_year")
    rec["year"] = year
    rec["publication_date"] = item.get("publication_date")

    rec["abstract"] = ""
    inv = item.get("abstract_inverted_index") or {}
    if inv:
        words = []
        for word, positions in inv.items():
            for pos in positions:
                words.append((pos, word))
        words.sort()
        rec["abstract"] = _clean_text(" ".join(w for _, w in words))

    rec["citation_count"] = item.get("cited_by_count") or 0
    rec["doi"] = item.get("doi")
    rec["url"] = item.get("doi") and f"https://doi.org/{item['doi'].replace('https://doi.org/', '')}"
    rec["arxiv_id"] = None
    locations = item.get("locations") or []
    for loc in locations:
        if loc and loc.get("pdf_url"):
            rec["url"] = loc["pdf_url"]
            break
    rec["match_score"] = _match_score(query, rec["title"], rec["year"], year_hint)
    return rec


def openalex_title_search(
    title_query: str,
    year_hint: int = None,
    cutoff_date: str = None,
    per_page: int = 5,
) -> Optional[Dict]:
    """Find a single paper on OpenAlex by title and return a normalized record."""
    try:
        _throttle("openalex", OPENALEX_MIN_INTERVAL)
        rsp = requests.get(
            OPENALEX_WORKS_URL,
            params={
                "search": title_query,
                "per-page": per_page,
                "select": "id,display_name,publication_year,publication_date,doi,primary_location,authorships,cited_by_count,abstract_inverted_index,locations",
            },
            timeout=20,
        )
        if rsp.status_code != 200:
            print(f"      ⚠️ OpenAlex HTTP {rsp.status_code}")
            return None
        results = rsp.json().get("results", [])
    except Exception as e:
        print(f"      ⚠️ OpenAlex Error: {e}")
        return None

    best, best_score = None, 0
    for item in results:
        rec = _openalex_to_record(item, title_query, year_hint)
        if not rec["title"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] > best_score:
            best, best_score = rec, rec["match_score"]
    if best and best_score > MATCH_THRESHOLD:
        return best
    return None


# --- PUBMED ---


def _pubmed_to_record(item: Dict, query: str, year_hint=None) -> Dict:
    rec = _empty_record("pubmed")

    title = item.get("title") or ""
    rec["title"] = _clean_text(title)

    authors = []
    for a in item.get("authors") or []:
        name = " ".join(
            part
            for part in [a.get("firstname"), a.get("lastname")] if part
        ) or a.get("name")
        if name:
            authors.append(_clean_text(name))
    rec["authors"] = authors

    rec["venue"] = _clean_text(item.get("fulljournalname") or "")
    rec["journal"] = rec["venue"] or None

    pubdate = item.get("pubdate") or ""
    rec["publication_date"] = pubdate[:10] if pubdate else None
    rec["year"] = _year_from_date(rec["publication_date"])

    rec["abstract"] = _clean_text(item.get("abstract") or "")
    rec["citation_count"] = 0
    rec["doi"] = item.get("elocationid")
    rec["url"] = f"https://pubmed.ncbi.nlm.nih.gov/{item.get('uid')}/" if item.get("uid") else None
    rec["arxiv_id"] = None
    rec["match_score"] = _match_score(query, rec["title"], rec["year"], year_hint)
    return rec


def pubmed_title_search(
    title_query: str,
    year_hint: int = None,
    cutoff_date: str = None,
    retmax: int = 5,
) -> Optional[Dict]:
    """Find a single paper on PubMed by title and return a normalized record."""
    try:
        # Step 1: search for PMIDs
        _throttle("pubmed", PUBMED_MIN_INTERVAL)
        rsp = requests.get(
            PUBMED_ESSEARCH_URL,
            params={
                "db": "pubmed",
                "term": f"({title_query})[Title]",
                "retmax": retmax,
                "retmode": "json",
            },
            timeout=20,
        )
        if rsp.status_code != 200:
            print(f"      ⚠️ PubMed ESearch HTTP {rsp.status_code}")
            return None
        id_list = rsp.json().get("esearchresult", {}).get("idlist", [])
        if not id_list:
            return None

        # Step 2: fetch summaries for found PMIDs
        _throttle("pubmed", PUBMED_MIN_INTERVAL)
        rsp2 = requests.get(
            PUBMED_ESUMMARY_URL,
            params={
                "db": "pubmed",
                "id": ",".join(id_list),
                "retmode": "json",
            },
            timeout=20,
        )
        if rsp2.status_code != 200:
            print(f"      ⚠️ PubMed ESummary HTTP {rsp2.status_code}")
            return None
        result = rsp2.json().get("result", {})
    except Exception as e:
        print(f"      ⚠️ PubMed Error: {e}")
        return None

    best, best_score = None, 0
    for uid in id_list:
        item = result.get(uid, {})
        rec = _pubmed_to_record(item, title_query, year_hint)
        if not rec["title"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] > best_score:
            best, best_score = rec, rec["match_score"]
    if best and best_score > MATCH_THRESHOLD:
        return best
    return None


# --- IEEE XPLOR ---


def _ieee_to_record(item: Dict, query: str, year_hint=None) -> Dict:
    rec = _empty_record("ieee")
    rec["title"] = _clean_text(item.get("title") or "")

    authors = []
    for a in item.get("authors") or []:
        name = a.get("full_name") or a.get("name")
        if name:
            authors.append(_clean_text(name))
    rec["authors"] = authors

    rec["venue"] = _clean_text(item.get("publication_title") or "")
    rec["journal"] = rec["venue"] or None

    year = item.get("publication_year")
    rec["year"] = year
    rec["publication_date"] = item.get("publication_date")

    rec["abstract"] = _clean_text(item.get("abstract") or "")
    rec["citation_count"] = 0
    rec["doi"] = item.get("doi")
    rec["url"] = item.get("html_url") or item.get("pdf_url")
    rec["arxiv_id"] = None
    rec["match_score"] = _match_score(query, rec["title"], rec["year"], year_hint)
    return rec


def ieee_title_search(
    title_query: str,
    year_hint: int = None,
    cutoff_date: str = None,
    max_records: int = 5,
) -> Optional[Dict]:
    """Find a single paper on IEEE Xplore by title and return a normalized record."""
    if not IEEE_API_KEY:
        return None
    try:
        articles = []
        for attempt in range(2):
            _throttle("ieee", IEEE_MIN_INTERVAL)
            rsp = requests.get(
                IEEE_SEARCH_URL,
                params={
                    "apikey": IEEE_API_KEY,
                    "query": f'"{title_query.strip()}"',
                    "format": "json",
                    "max_records": max_records,
                },
                timeout=20,
            )
            # 596 is IEEE Xplore's rate-limit response; 429/503 likewise.
            # Back off once and retry instead of dropping the source outright.
            if rsp.status_code in (429, 503, 596) and attempt == 0:
                backoff = 10.0 + random.uniform(0, 2.0)
                print(
                    f"      ⚠️ IEEE HTTP {rsp.status_code}; backing off "
                    f"{backoff:.0f}s and retrying once"
                )
                time.sleep(backoff)
                continue
            break
        if rsp.status_code != 200:
            print(f"      ⚠️ IEEE HTTP {rsp.status_code}")
            return None
        data = rsp.json()
        articles = data.get("articles") or []
    except Exception as e:
        print(f"      ⚠️ IEEE Error: {e}")
        return None

    best, best_score = None, 0
    for item in articles:
        rec = _ieee_to_record(item, title_query, year_hint)
        if not rec["title"]:
            continue
        if not _record_is_valid(rec, cutoff_date):
            continue
        if rec["match_score"] > best_score:
            best, best_score = rec, rec["match_score"]
    if best and best_score > MATCH_THRESHOLD:
        return best
    return None


_SEARCHERS = {
    "s2": s2_title_search,
    "arxiv": arxiv_title_search,
    "crossref": crossref_title_search,
    "openalex": openalex_title_search,
    "pubmed": pubmed_title_search,
    "ieee": ieee_title_search,
}


# --- UNIFIED ENRICHMENT ---


def _merge_records(records: List[Dict]) -> Optional[Dict]:
    """Merge records from several sources, filling gaps left by the primary."""
    if not records:
        return None

    # Primary: prefer a record that carries an abstract, then a richer one.
    def priority(rec: Dict):
        return (
            1 if rec.get("abstract") else 0,
            len(rec.get("authors") or []),
            rec.get("match_score", 0),
        )

    ordered = sorted(records, key=priority, reverse=True)
    primary = dict(ordered[0])

    for rec in ordered[1:]:
        if rec["source"] not in primary["sources"]:
            primary["sources"].append(rec["source"])
        # Only borrow fields from a source that found the same paper, otherwise
        # a fuzzy match could inject another paper's DOI into the BibTeX entry.
        same_paper = (
            fuzz.ratio(primary["title"].lower(), rec["title"].lower()) >= 90
        )
        if not same_paper:
            continue
        for field in (
            "abstract",
            "doi",
            "journal",
            "volume",
            "pages",
            "publication_date",
            "arxiv_id",
            "url",
        ):
            if not primary.get(field) and rec.get(field):
                primary[field] = rec[field]
        if not primary.get("authors") and rec.get("authors"):
            primary["authors"] = rec["authors"]
        if not primary.get("venue") and rec.get("venue"):
            primary["venue"] = rec["venue"]
        if not primary.get("year") and rec.get("year"):
            primary["year"] = rec["year"]
        if rec.get("citation_count", 0) > primary.get("citation_count", 0):
            primary["citation_count"] = rec["citation_count"]

    primary["title"] = primary.get("title") or ""
    primary["sources"] = sorted(set(primary["sources"]))
    return primary


def enrich_paper(
    title: str,
    year_hint: int = None,
    cutoff_date: str = None,
    sources: tuple = DEFAULT_SOURCES,
    prefetched: Optional[Dict] = None,
) -> Optional[Dict]:
    """Look a paper up across Semantic Scholar, arXiv and Crossref.

    Every source is queried (unless it already supplied ``prefetched``), the
    matches are merged into one normalized record, and the first record with an
    abstract wins. Returns ``None`` when no source matches the title.
    """
    records: List[Dict] = []
    if prefetched:
        records.append(dict(prefetched))
    seen_sources = {r["source"] for r in records}

    for source in sources:
        if source in seen_sources:
            continue
        searcher = _SEARCHERS.get(source)
        if not searcher:
            continue
        try:
            result = searcher(title, year_hint, cutoff_date)
            if source == "s2" and result:
                result = _s2_to_record(result, title, year_hint)
                if not _record_is_valid(result, cutoff_date):
                    result = None
        except Exception as e:
            print(f"      ⚠️ {SOURCE_NAMES.get(source, source)} error: {e}")
            result = None
        if result:
            records.append(result)

    return _merge_records(records)


def source_status() -> str:
    """Short human-readable summary of the configured literature sources."""
    return "sources=" + ", ".join(SOURCE_NAMES[s] for s in DEFAULT_SOURCES)
