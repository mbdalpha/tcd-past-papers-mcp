"""Fetches the past paper index pages, keeps a cached catalog, and answers lookups."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import parse
from .config import CACHE_DIR, INDEX_MAX_AGE, Credentials, load_credentials
from .parse import Paper

log = logging.getLogger(__name__)

ALLOWED_HOST = "www.tcd.ie"
CATALOG_VERSION = 1
USER_AGENT = "tcd-past-papers-mcp (+https://github.com/mbdalpha/tcd-past-papers-mcp)"


class FetchError(Exception):
    pass


def check_url(url: str) -> str:
    """Credentials only ever go to www.tcd.ie over https."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != ALLOWED_HOST:
        raise FetchError(f"Refusing to fetch {url}: only https://{ALLOWED_HOST}/ URLs are allowed.")
    return url


class Fetcher:
    def __init__(self, credentials: Credentials | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._credentials = credentials
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            creds = self._credentials or load_credentials()
            self._client = httpx.AsyncClient(
                auth=httpx.BasicAuth(creds.username, creds.password),
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
                timeout=httpx.Timeout(60, connect=15),
                transport=self._transport,
            )
        return self._client

    async def get(self, url: str, max_bytes: int = 60_000_000) -> httpx.Response:
        check_url(url)
        client = self._get_client()
        try:
            resp = await client.get(url)
        except httpx.HTTPError as exc:
            raise FetchError(f"Could not reach {url}: {exc}") from exc
        check_url(str(resp.url))  # a redirect off www.tcd.ie is not followed further
        if resp.status_code == 401:
            raise FetchError(
                "www.tcd.ie rejected the username/password (HTTP 401). Check the credentials file: it needs the "
                "college username and the local web access password."
            )
        if resp.status_code == 404:
            raise FetchError(f"Not found on www.tcd.ie (HTTP 404): {url}")
        if resp.status_code >= 400:
            raise FetchError(f"www.tcd.ie returned HTTP {resp.status_code} for {url}")
        if len(resp.content) > max_bytes:
            raise FetchError(f"{url} is larger than {max_bytes} bytes")
        return resp

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


# ----- name matching ----------------------------------------------------------------

_ROMAN = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5"}


def norm_name(name: str) -> str:
    """'INFORMATION MANAGEMENT I - MCQ' and 'Information Management 1' both become 'INFORMATIONMANAGEMENT1'."""
    name = re.sub(r"\(.*?\)|\bMCQ\b|\b(?:SECTION\s+)?NOT\s+AVAILABLE\b|\bPAPER\s+[A-Z0-9]+\b", " ", name.upper())
    words = re.findall(r"[A-Z0-9]+", name.replace("&", " AND "))
    words = [_ROMAN.get(w, w) if i == len(words) - 1 else w for i, w in enumerate(words)]
    return "".join(words)


@dataclass
class Module:
    code: str
    names: list[str] = field(default_factory=list)
    subjects: list[str] = field(default_factory=list)
    papers: list[Paper] = field(default_factory=list)

    @property
    def main_name(self) -> str:
        """The normalised name used on most of this module's papers (some index rows are mislabelled)."""
        counts: dict[str, int] = {}
        for p in self.papers:
            n = norm_name(p.module_name)
            if n:
                counts[n] = counts.get(n, 0) + 1
        return max(counts, key=lambda n: counts[n]) if counts else ""

    @property
    def years(self) -> list[str]:
        return sorted({p.year for p in self.papers if p.url}, reverse=True)


class Catalog:
    def __init__(self, papers: list[Paper], built_at: float, errors: list[str] | None = None):
        self.papers = papers
        self.built_at = built_at
        self.errors = errors or []
        self.by_id: dict[str, Paper] = {}
        self.id_of: dict[int, str] = {}
        self.by_url: dict[str, Paper] = {}
        self.modules: dict[str, Module] = {}
        self._by_norm: dict[str, set[str]] = defaultdict(set)
        for p in papers:
            base = f"{p.year}:{p.paper_code or p.module_code}"
            pid, n = base, 1
            while pid in self.by_id:
                n += 1
                pid = f"{base}#{n}"
            self.by_id[pid] = p
            self.id_of[id(p)] = pid
            if p.url:
                self.by_url.setdefault(p.url, p)
            m = self.modules.setdefault(p.module_code, Module(p.module_code))
            m.papers.append(p)
            if p.module_name and p.module_name not in m.names:
                m.names.append(p.module_name)
            if p.subject and p.subject not in m.subjects:
                m.subjects.append(p.subject)
        for m in self.modules.values():
            m.papers.sort(key=lambda p: (p.year, p.sitting, p.paper_code), reverse=True)
            if m.main_name and m.papers[0].kind == "annual":
                # scholarship paper names ("Paper 1") are too generic to match across courses
                self._by_norm[m.main_name].add(m.code)

    def paper_id(self, p: Paper) -> str:
        return self.id_of[id(p)]

    def years(self) -> list[str]:
        return sorted({p.year for p in self.papers}, reverse=True)

    def related(self, code: str) -> list[str]:
        """Other module codes with the same name: the old code after a renumbering (CS3071 -> CSU33071),
        or a variant for another programme (CSU33D03 for CSU33031)."""
        m = self.modules.get(code)
        if not m or not m.main_name:
            return []
        return sorted(self._by_norm.get(m.main_name, set()) - {code})

    def resolve_module(self, query: str) -> Module | None:
        q = query.strip().upper().replace(" ", "")
        if q in self.modules:
            return self.modules[q]
        p = self.find_paper(query)
        if p:
            return self.modules.get(p.module_code)
        return None

    def find_paper(self, ref: str) -> Paper | None:
        ref = ref.strip()
        return self.by_id.get(ref) or self.by_url.get(ref)

    def search(self, query: str, year: str | None = None, kind: str | None = None) -> list[Module]:
        q = query.strip()
        qc = q.upper().replace(" ", "")
        words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w]
        scored: list[tuple[int, Module]] = []
        for m in self.modules.values():
            papers = [p for p in m.papers if (not year or p.year == year) and (not kind or p.kind == kind)]
            if not papers:
                continue
            score = 0
            if qc and m.code == qc:
                score = 100
            elif len(qc) >= 3 and re.fullmatch(r"[A-Z]+\d[A-Z0-9]*", qc) and m.code.startswith(qc):
                score = 80
            elif len(qc) >= 4 and any(p.paper_code.upper().startswith(qc) for p in papers):
                score = 70
            elif words:
                hay = " ".join(m.names + m.subjects + [m.code]).lower()
                hay_words = set(re.findall(r"[a-z0-9]+", hay))
                if all(w in hay_words or (len(w) >= 4 and w in hay) for w in words):
                    score = 50 if all(w in hay_words for w in words) else 30
                    if any(q.lower() == n.lower() for n in m.names):
                        score = 90
            if score:
                scored.append((score, m))
        scored.sort(key=lambda t: (-t[0], -len(t[1].years), t[1].code))
        return [m for _, m in scored]

    def subjects(self, year: str | None = None, kind: str | None = None) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for p in self.papers:
            if (not year or p.year == year) and (not kind or p.kind == kind):
                out[p.subject].add(p.module_code)
        return out

    # ----- persistence --------------------------------------------------------------

    def to_json(self) -> dict:
        return {
            "version": CATALOG_VERSION,
            "built_at": self.built_at,
            "errors": self.errors,
            "papers": [p.to_dict() for p in self.papers],
        }

    @classmethod
    def from_json(cls, data: dict) -> Catalog:
        if data.get("version") != CATALOG_VERSION:
            raise ValueError("old catalog format")
        return cls([Paper(**p) for p in data["papers"]], data["built_at"], data.get("errors"))


async def build_catalog(fetcher: Fetcher, concurrency: int = 4) -> Catalog:
    annual_html = parse.decode((await fetcher.get(parse.ANNUAL_URL)).content)
    schol_html = parse.decode((await fetcher.get(parse.SCHOLARSHIP_URL)).content)
    pages = parse.annual_pages(annual_html) + parse.scholarship_pages(schol_html)
    if not pages:
        raise FetchError("Found no year pages on the past papers landing pages; the site layout may have changed.")
    sem = asyncio.Semaphore(concurrency)
    errors: list[str] = []

    async def one(link: parse.IndexLink) -> list[Paper]:
        async with sem:
            try:
                resp = await fetcher.get(link.url)
            except FetchError as exc:
                errors.append(f"{link.kind} {link.year}: {exc}")
                return []
        html = parse.decode(resp.content)
        fn = parse.parse_annual if link.kind == "annual" else parse.parse_scholarship
        return fn(html, str(resp.url), link.year)

    results = await asyncio.gather(*(one(link) for link in pages))
    papers = [p for batch in results for p in batch]
    if not papers:
        raise FetchError("Parsed no papers from the index pages. " + "; ".join(errors))
    return Catalog(papers, time.time(), errors)


class Store:
    """Catalog cache on disk plus a PDF cache."""

    def __init__(self, fetcher: Fetcher, cache_dir: Path = CACHE_DIR, max_age: float = INDEX_MAX_AGE):
        self.fetcher = fetcher
        self.cache_dir = cache_dir
        self.max_age = max_age
        self._catalog: Catalog | None = None
        self._lock = asyncio.Lock()

    @property
    def catalog_file(self) -> Path:
        return self.cache_dir / "catalog.json"

    def _load_cached(self) -> Catalog | None:
        try:
            return Catalog.from_json(json.loads(self.catalog_file.read_text()))
        except (OSError, ValueError, TypeError, KeyError):
            return None

    async def catalog(self, refresh: bool = False) -> Catalog:
        async with self._lock:
            if self._catalog is None and not refresh:
                self._catalog = self._load_cached()
            fresh = self._catalog and time.time() - self._catalog.built_at < self.max_age
            if fresh and not refresh:
                return self._catalog  # type: ignore[return-value]
            try:
                cat = await build_catalog(self.fetcher)
            except FetchError:
                if self._catalog is not None and not refresh:
                    log.warning("Index refresh failed; using the cached catalog", exc_info=True)
                    return self._catalog
                raise
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.catalog_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(cat.to_json()))
            tmp.replace(self.catalog_file)
            self._catalog = cat
            return cat

    async def pdf(self, url: str) -> bytes:
        key = hashlib.sha256(url.encode()).hexdigest()[:24]
        path = self.cache_dir / "pdfs" / f"{key}.pdf"
        if path.exists():
            return path.read_bytes()
        resp = await self.fetcher.get(url)
        data = resp.content
        if not data.startswith(b"%PDF"):
            ctype = resp.headers.get("content-type", "?")
            raise FetchError(f"Expected a PDF from {url} but got {ctype}.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data
