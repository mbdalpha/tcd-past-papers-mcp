"""Parse the Academic Registry's past paper index pages.

Two page shapes exist:

* Annual pages (one per academic year): an <h2> per module prefix or subject, an
  <h3> per sitting (Semester 1, Semester 2, Annual, ...), then a table of
  module code | module name | paper code. The paper code cell holds a link to the
  PDF, or plain text when the paper was not published (MCQ papers, for instance).
* Foundation Scholarship pages: an <h2> per course (often inside the table), then
  rows of paper name | paper number, the number linking to the PDF.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

ROOT = "https://www.tcd.ie/academicregistry/exams/past-papers/"
ANNUAL_URL = ROOT + "annual/"
SCHOLARSHIP_URL = ROOT + "scholarship/"

_WS = re.compile(r"\s+")
_YEAR_SUFFIX = re.compile(r"[\s,]*(?:modules)?[\s,]*(?:20\d\d|19\d\d)\s*[/-]\s*(?:20)?\d\d\s*$", re.I)
_CODE = re.compile(r"^[A-Z]{1,5}\d[A-Z0-9]{1,8}$")


def clean(text: str) -> str:
    return _WS.sub(" ", unescape(text).replace("\xa0", " ")).strip()


def safe_url(base: str, href: str) -> str:
    """Resolve href against base and percent-encode spaces and other unsafe characters."""
    parts = urlsplit(urljoin(base, href.strip()))
    path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme or "https", parts.netloc, path, parts.query, ""))


@dataclass
class Paper:
    year: str  # academic year, e.g. "2025/26"
    kind: str  # "annual" or "scholarship"
    subject: str  # section heading, e.g. "CS CSU ST STU" or "Computer Science"
    sitting: str  # "Semester 1", "Annual", ... ("" when the page has none)
    module_code: str  # "CSU33031"; for scholarship papers "XSCH" + paper number
    module_name: str
    paper_code: str  # "CSU33031-1"
    url: str | None  # None when the paper is listed but not published online

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Row:
    h2: str
    anchor: str  # name/id of an anchor inside the h2, which recent pages set to the subject name
    h3: str
    cells: list[str]
    links: list[list[tuple[str, str]]]  # per cell: (href, text)


class _TableParser(HTMLParser):
    """Collects table rows, remembering the latest h2/h3 heading seen before each row."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[Row] = []
        self.h2 = ""
        self.h3 = ""
        self.anchor = ""
        self._heading_anchor = ""
        self._heading: str | None = None
        self._heading_text: list[str] = []
        self._row: Row | None = None
        self._cell: list[str] | None = None
        self._cell_links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._link_text: list[str] = []
        self._is_header_cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("h2", "h3"):
            self._heading = tag
            self._heading_text = []
            self._heading_anchor = ""
        elif tag == "tr":
            self._finish_row()
            self._row = Row(self.h2, self.anchor, self.h3, [], [])
        elif tag in ("td", "th") and self._row is not None:
            self._finish_cell()
            self._cell = []
            self._cell_links = []
            self._is_header_cell = tag == "th"
        elif tag == "a":
            a = dict(attrs)
            if self._heading == "h2" and (a.get("name") or a.get("id")):
                self._heading_anchor = clean(a.get("name") or a.get("id") or "")
            href = a.get("href")
            if href:
                self._href = href
                self._link_text = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == self._heading:
            text = clean("".join(self._heading_text))
            if tag == "h2":
                self.h2, self.h3, self.anchor = text, "", self._heading_anchor
                if self._row is not None:
                    self._row.h2, self._row.h3, self._row.anchor = text, "", self.anchor
            else:
                self.h3 = text
                if self._row is not None:
                    self._row.h3 = text
            self._heading = None
        elif tag == "a" and self._href is not None:
            if self._cell is not None:
                self._cell_links.append((self._href, clean("".join(self._link_text))))
            self._href = None
        elif tag in ("td", "th"):
            self._finish_cell()
        elif tag == "tr" or tag == "table":
            self._finish_row()

    def handle_data(self, data: str) -> None:
        if self._heading is not None:
            self._heading_text.append(data)
            return  # heading cells are not data cells
        if self._cell is not None:
            self._cell.append(data)
        if self._href is not None:
            self._link_text.append(data)

    def _finish_cell(self) -> None:
        if self._cell is None or self._row is None:
            return
        if not self._is_header_cell:
            self._row.cells.append(clean("".join(self._cell)))
            self._row.links.append(self._cell_links)
        self._cell = None
        self._cell_links = []

    def _finish_row(self) -> None:
        self._finish_cell()
        if self._row is not None and any(self._row.cells):
            self.rows.append(self._row)
        self._row = None

    def close(self) -> None:
        super().close()
        self._finish_row()


def _rows(html: str) -> list[Row]:
    p = _TableParser()
    p.feed(html)
    p.close()
    return p.rows


def subject_name(heading: str) -> str:
    """'BIU Modules, 2025/26' -> 'BIU'; 'Computer Science 2012/13' -> 'Computer Science'."""
    name = _YEAR_SUFFIX.sub("", heading).strip(" ,")
    name = re.sub(r"\s+Modules$", "", name, flags=re.I)
    return name


def year_label(text: str) -> str | None:
    """Find an academic year in text: '2025/26', '2012-2013', 'annual-1819', 'scholarship-2526'."""
    m = re.search(r"(20\d\d)\s*[/-]\s*(?:20)?(\d\d)\b", text)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m = re.search(r"(?<!\d)(\d\d)(\d\d)(?!\d)", text)
    if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
        return f"20{m.group(1)}/{m.group(2)}"
    return None


def parse_annual(html: str, page_url: str, year: str) -> list[Paper]:
    papers: list[Paper] = []
    for row in _rows(html):
        if len(row.cells) < 3:
            continue
        code, name = row.cells[0], row.cells[1]
        code = code.replace(" ", "").upper()
        if not _CODE.match(code):
            continue  # header rows, prefix legend, notes
        subject = row.anchor or subject_name(row.h2)
        sitting = row.h3
        found = False
        for cell_text, cell_links in zip(row.cells[2:], row.links[2:], strict=True):
            for href, text in cell_links:
                if not href.lower().split("?")[0].endswith(".pdf"):
                    continue
                found = True
                papers.append(
                    Paper(year, "annual", subject, sitting, code, name, text or code, safe_url(page_url, href))
                )
            if not cell_links:
                for token in cell_text.replace(",", " ").split():
                    token = token.upper()
                    if token.startswith(code[:3]) and len(token) > 3:
                        found = True
                        papers.append(Paper(year, "annual", subject, sitting, code, name, token, None))
        if not found:
            papers.append(Paper(year, "annual", subject, sitting, code, name, "", None))
    return papers


def parse_scholarship(html: str, page_url: str, year: str) -> list[Paper]:
    papers: list[Paper] = []
    for row in _rows(html):
        if not row.h2 or len(row.cells) < 2:
            continue
        name = row.cells[0]
        for cell_links in row.links[1:]:
            for href, text in cell_links:
                if not href.lower().split("?")[0].endswith(".pdf"):
                    continue
                num = re.sub(r"\D", "", text) or re.sub(r"\D", "", href.rsplit("/", 1)[-1])
                code = f"XSCH{num}" if num else ""
                papers.append(
                    Paper(
                        year,
                        "scholarship",
                        subject_name(row.h2),
                        "Foundation Scholarship",
                        code,
                        name,
                        code or text,
                        safe_url(page_url, href),
                    )
                )
    return papers


@dataclass
class IndexLink:
    url: str
    year: str
    kind: str


def _links(html: str) -> list[tuple[str, str]]:
    return [
        (m.group(1), clean(re.sub(r"<[^>]+>", "", m.group(2))))
        for m in re.finditer(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I)
    ]


def annual_pages(html: str) -> list[IndexLink]:
    """Year pages linked from the annual landing page."""
    out: dict[str, IndexLink] = {}
    for href, _ in _links(html):
        url = safe_url(ANNUAL_URL, href)
        m = re.match(re.escape(ROOT) + r"(annual-[\d-]+|\d{4})/(?:index\.php)?$", url)
        if m:
            year = year_label(m.group(1))
            if year:
                out[url] = IndexLink(url, year, "annual")
    return list(out.values())


def scholarship_pages(html: str) -> list[IndexLink]:
    """Year pages linked from the scholarship landing page."""
    out: dict[str, IndexLink] = {}
    for href, text in _links(html):
        if "scholarship" not in text.lower():
            continue
        year = year_label(text)
        if year:
            url = safe_url(SCHOLARSHIP_URL, href)
            out[url] = IndexLink(url, year, "scholarship")
    return list(out.values())


def decode(data: bytes) -> str:
    """Pages claim UTF-8 but some contain stray Windows-1252 bytes."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return _mixed(data)


def _mixed(data: bytes) -> str:
    out = []
    for line in data.split(b"\n"):
        try:
            out.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            out.append(line.decode("cp1252", errors="replace"))
    return "\n".join(out)
