from __future__ import annotations

import io
import threading
from dataclasses import dataclass

import pypdfium2 as pdfium

# PDFium is not thread-safe, and tools run these functions in worker threads.
_LOCK = threading.Lock()

# Below this many characters per page on average, treat the PDF as a scan.
SCANNED_CHARS_PER_PAGE = 120


@dataclass
class PdfText:
    page_count: int
    pages: list[tuple[int, str]]  # (1-based page number, text)
    scanned: bool


def parse_pages(spec: str | None, count: int) -> list[int]:
    """'1-3,5' -> [1, 2, 3, 5], clipped to the document. None or '' -> all pages."""
    if not spec or not spec.strip():
        return list(range(1, count + 1))
    out: list[int] = []
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        lo, dash, hi = part.partition("-")
        try:
            a = int(lo) if lo else 1
            b = int(hi) if hi else (count if dash else a)
        except ValueError as exc:
            raise ValueError(f"Bad page range {part!r}; use something like '1-3,5'.") from exc
        for n in range(max(1, a), min(count, b) + 1):
            if n not in out:
                out.append(n)
    if not out:
        raise ValueError(f"No pages in {spec!r}; the paper has {count} pages.")
    return out


def _page_text(doc: pdfium.PdfDocument, index: int) -> str:
    page = doc[index]
    textpage = page.get_textpage()
    try:
        return textpage.get_text_range().replace("\r\n", "\n").strip()
    finally:
        textpage.close()
        page.close()


def extract_text(data: bytes, pages: str | None = None) -> PdfText:
    with _LOCK:
        doc = pdfium.PdfDocument(data)
        try:
            count = len(doc)
            texts = {i: _page_text(doc, i) for i in range(count)}
        finally:
            doc.close()
    nums = parse_pages(pages, count)
    scanned = sum(len(t) for t in texts.values()) < SCANNED_CHARS_PER_PAGE * max(1, count)
    return PdfText(count, [(n, texts[n - 1]) for n in nums], scanned)


def render_pages(
    data: bytes, pages: str | None, dpi: int = 110, max_pages: int = 6
) -> tuple[int, list[tuple[int, bytes]]]:
    """PNG renders of the requested pages, at most max_pages of them."""
    out: list[tuple[int, bytes]] = []
    with _LOCK:
        doc = pdfium.PdfDocument(data)
        try:
            count = len(doc)
            for n in parse_pages(pages, count)[:max_pages]:
                page = doc[n - 1]
                try:
                    image = page.render(scale=dpi / 72).to_pil()
                finally:
                    page.close()
                buf = io.BytesIO()
                image.save(buf, format="PNG", optimize=True)
                out.append((n, buf.getvalue()))
        finally:
            doc.close()
    return count, out
