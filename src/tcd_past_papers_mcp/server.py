from __future__ import annotations

import asyncio
import base64
import functools
import logging
import re
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from . import pdf
from .catalog import Catalog, FetchError, Module, Store
from .config import DOWNLOAD_DIR, CredentialsError
from .parse import Paper

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITES_FILES = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)

Kind = Literal["annual", "scholarship"]
YearArg = Annotated[str | None, Field(description="Academic year like '2023/24'. Omit for all years.")]
KindArg = Annotated[
    Kind | None,
    Field(description="'annual' for module exams, 'scholarship' for Foundation Scholarship papers. Omit for both."),
]
PaperArg = Annotated[str, Field(description="A paper id from list_papers, like '2023/24:CSU33031-2', or a paper URL.")]


def _guard(fn):
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except (FetchError, CredentialsError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    return wrapper


def _year_arg(year: str | None) -> str | None:
    if not year:
        return None
    m = re.search(r"(20\d\d)\s*[/-]?\s*(?:20)?(\d\d)?", year)
    if not m:
        raise ValueError(f"Year {year!r} not understood; use the form 2023/24.")
    start = int(m.group(1))
    if m.group(2) is None:  # "2024" means the year whose exams were sat in 2024: 2023/24
        start -= 1
    return f"{start}/{(start + 1) % 100:02d}"


def _paper_line(cat: Catalog, p: Paper) -> str:
    sitting = f" {p.sitting}" if p.sitting and p.kind == "annual" else ""
    name = f" ({p.module_name})" if p.kind == "scholarship" else ""
    if p.url:
        return f"- {p.year}{sitting}: {p.paper_code}{name}  id={cat.paper_id(p)}"
    what = p.paper_code or "paper"
    return f"- {p.year}{sitting}: {what}{name} listed but not published online"


def _module_header(m: Module) -> str:
    names = " / ".join(m.names[:3])
    return f"{m.code}  {names}  [{', '.join(m.subjects[:2])}]"


def _safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "paper"


def build_server(store: Store) -> MCPServer:
    mcp = MCPServer(
        name="tcd-past-papers",
        title="TCD past exam papers",
        instructions=(
            "Past exam papers from Trinity College Dublin's Academic Registry (2012/13 onwards), for annual module "
            "exams and Foundation Scholarship. Find a module with search_modules (module code like CSU33031, or "
            "words from its name), list its papers with list_papers, then read one with read_paper (text, or page "
            "images for scans and maths-heavy papers). save_papers downloads PDFs to disk. Module codes changed "
            "around 2018 (CS3031 became CSU33031); list_papers includes papers under related codes. Years are "
            "academic years: 2023/24 holds the exams sat in Dec 2023 and spring/summer 2024. MCQ papers and "
            "reassessment papers are not published."
        ),
    )
    tool = functools.partial(mcp.tool, structured_output=False)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @tool(annotations=READ_ONLY)
    @_guard
    async def search_modules(
        query: Annotated[
            str,
            Field(
                description="Module code or prefix (CSU33031, CSU3, CS3031), paper code, "
                "or words from the module name ('computer networks')."
            ),
        ],
        year: YearArg = None,
        kind: KindArg = None,
        limit: Annotated[int, Field(ge=1, le=200)] = 25,
    ) -> str:
        """Find modules by code or name. Shows each module's name, subject and the years with papers online."""
        cat = await store.catalog()
        hits = cat.search(query, _year_arg(year), kind)
        if not hits:
            return f"No modules match {query!r}. Try fewer words, part of the code, or list_subjects."
        lines = [f"{len(hits)} module(s) match {query!r}" + (f" (showing {limit})" if len(hits) > limit else "") + ":"]
        for m in hits[:limit]:
            years = ", ".join(m.years) or "none online"
            line = f"- {_module_header(m)}  papers: {years}"
            rel = cat.related(m.code)
            if rel:
                line += f"  related codes: {', '.join(rel)}"
            lines.append(line)
        return "\n".join(lines)

    @tool(annotations=READ_ONLY)
    @_guard
    async def list_papers(
        module: Annotated[str, Field(description="Module code, e.g. CSU33031 or XSCH3071 for a scholarship paper.")],
        include_related: Annotated[
            bool,
            Field(
                description="Also list papers filed under related codes (the "
                "pre-2018 code, or another code with the same name)."
            ),
        ] = True,
        year: YearArg = None,
    ) -> str:
        """List every past paper for a module, newest first, with the ids read_paper and save_papers take."""
        cat = await store.catalog()
        m = cat.resolve_module(module)
        if m is None:
            hits = cat.search(module)
            if len(hits) == 1:
                m = hits[0]
            else:
                suggestion = ", ".join(h.code for h in hits[:8])
                raise ToolError(
                    f"No module {module!r}."
                    + (f" Did you mean: {suggestion}?" if suggestion else " Use search_modules to find the code.")
                )
        y = _year_arg(year)
        codes = [m.code] + (cat.related(m.code) if include_related else [])
        out: list[str] = []
        for code in codes:
            mod = cat.modules[code]
            papers = [p for p in mod.papers if not y or p.year == y]
            if not papers:
                continue
            out.append(("" if not out else "\n") + _module_header(mod))
            out += [_paper_line(cat, p) for p in papers]
        if not out:
            return f"{m.code} has no papers{f' in {y}' if y else ''}."
        return "\n".join(out)

    @tool(annotations=READ_ONLY)
    @_guard
    async def list_subjects(year: YearArg = None, kind: KindArg = None) -> str:
        """List subjects (module prefixes, schools, or scholarship courses) and how many modules each has.
        Use search_modules with a subject's prefix (e.g. 'CSU') to list its modules."""
        cat = await store.catalog()
        subs = cat.subjects(_year_arg(year), kind)
        lines = [f"Years indexed: {', '.join(cat.years())}"]
        lines += [
            f"- {s or '(no heading)'}: {len(codes)} modules"
            for s, codes in sorted(subs.items(), key=lambda t: t[0].lower())
        ]
        return "\n".join(lines)

    @tool(annotations=READ_ONLY)
    @_guard
    async def read_paper(
        paper: PaperArg,
        pages: Annotated[str | None, Field(description="Pages to read, like '1-3,5'. Omit for all.")] = None,
        images: Annotated[
            bool,
            Field(
                description="Return page images instead of text (up to 6 pages a call). "
                "Use for diagrams, maths notation, or scanned papers."
            ),
        ] = False,
    ) -> list[TextContent | ImageContent]:
        """Read a past paper. Returns the text page by page; scanned papers come back as page images."""
        cat = await store.catalog()
        p = cat.find_paper(paper)
        if p is None:
            if paper.startswith("https://"):
                url, label = paper, paper
            else:
                raise ToolError(f"Unknown paper {paper!r}. Get ids from list_papers.")
        elif not p.url:
            raise ToolError(f"{paper} is listed but was not published online.")
        else:
            url = p.url
            label = (
                f"{p.module_code} {p.module_name}, {' '.join(filter(None, [p.year, p.sitting]))}, paper {p.paper_code}"
            )
        data = await store.pdf(url)
        if not images:
            text = await asyncio.to_thread(pdf.extract_text, data, pages)
            if not text.scanned:
                body = "\n\n".join(f"--- page {n}/{text.page_count} ---\n{t}" for n, t in text.pages)
                return [TextContent(type="text", text=f"{label}\n{url}\n\n{body}")]
        count, shots = await asyncio.to_thread(pdf.render_pages, data, pages)
        note = f"{label}\n{url}\n{count} pages."
        if not images:
            note += " The PDF has no text layer (a scan), so here are page images."
        if len(shots) < len(pdf.parse_pages(pages, count)):
            note += f" Showing pages {shots[0][0]}-{shots[-1][0]}; ask for more with pages=."
        out: list[TextContent | ImageContent] = [TextContent(type="text", text=note)]
        for n, png in shots:
            out.append(TextContent(type="text", text=f"page {n}/{count}"))
            out.append(ImageContent(type="image", data=base64.b64encode(png).decode(), mime_type="image/png"))
        return out

    @tool(annotations=WRITES_FILES)
    @_guard
    async def save_papers(
        papers: Annotated[list[str] | None, Field(description="Paper ids from list_papers.")] = None,
        module: Annotated[
            str | None, Field(description="Save every published paper for this module code instead.")
        ] = None,
        include_related: Annotated[
            bool, Field(description="With module: also save papers under related codes.")
        ] = True,
        directory: Annotated[
            str | None, Field(description=f"Folder to save into. Default {DOWNLOAD_DIR}/<module>.")
        ] = None,
    ) -> str:
        """Download past paper PDFs to disk and return their paths."""
        cat = await store.catalog()
        chosen: list[Paper] = []
        if module:
            m = cat.resolve_module(module)
            if m is None:
                raise ToolError(f"No module {module!r}. Use search_modules to find the code.")
            for code in [m.code] + (cat.related(m.code) if include_related else []):
                chosen += [p for p in cat.modules[code].papers if p.url]
        for ref in papers or []:
            p = cat.find_paper(ref)
            if p is None:
                raise ToolError(f"Unknown paper {ref!r}. Get ids from list_papers.")
            if not p.url:
                raise ToolError(f"{ref} is listed but was not published online.")
            chosen.append(p)
        if not chosen:
            raise ToolError("Nothing to save: pass papers=[ids] or module=CODE.")
        saved: list[str] = []
        failed: list[str] = []
        unique = list({cat.paper_id(p): p for p in chosen}.values())
        for p in unique:
            folder = Path(directory).expanduser() if directory else DOWNLOAD_DIR / _safe_name(module or p.module_code)
            folder.mkdir(parents=True, exist_ok=True)
            # ids are unique, so file names are too: 2023/24:CSU33031-2 -> 2023-24_CSU33031-2.pdf
            target = folder / f"{_safe_name(cat.paper_id(p).replace('/', '-').replace(':', '_'))}.pdf"
            try:
                target.write_bytes(await store.pdf(p.url))  # type: ignore[arg-type]
                saved.append(str(target))
            except FetchError as exc:
                failed.append(f"{cat.paper_id(p)}: {exc}")
        lines = [f"Saved {len(saved)} file(s):"] + [f"- {s}" for s in saved]
        if failed:
            lines += [f"Failed {len(failed)}:"] + [f"- {f}" for f in failed]
        return "\n".join(lines)

    @tool(annotations=READ_ONLY)
    @_guard
    async def refresh_index() -> str:
        """Re-download the index pages. The index refreshes itself weekly; use this when a paper that should be
        online is missing."""
        cat = await store.catalog(refresh=True)
        years = cat.years()
        msg = f"Indexed {len(cat.papers)} papers across {len(cat.modules)} modules, years {years[-1]} to {years[0]}."
        if cat.errors:
            msg += "\nSome pages failed:\n" + "\n".join(f"- {e}" for e in cat.errors)
        return msg

    return mcp
