# tcd-past-papers-mcp

[![CI](https://github.com/mbdalpha/tcd-past-papers-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/mbdalpha/tcd-past-papers-mcp/actions/workflows/ci.yml)

An [MCP](https://modelcontextprotocol.io) server that lets an AI agent find and read Trinity College Dublin past exam papers by module. It indexes the [Academic Registry's past paper pages](https://www.tcd.ie/academicregistry/exams/past-papers/annual/) (annual exams and Foundation Scholarship, 2012/13 onwards, about 20,000 papers), so you can ask things like "get me the last five Discrete Maths papers and quiz me on the pigeonhole questions".

It's the same idea as [cs-exams.com](https://cs-exams.com/), but it covers every subject and an agent can use it directly.

This is a student project. Trinity College Dublin doesn't run or endorse it. The papers belong to the college, and this tool doesn't copy or redistribute them. It fetches them with your own login, the same way your browser would.

## What you need

- A TCD account. The Registry pages sit behind HTTP Basic auth, which takes your college username and your **local web access password**. That's a separate password from your normal college one.
- [uv](https://docs.astral.sh/uv/) (or another way to run Python 3.12+).

## Setup

1. Put your credentials in `~/.config/tcd-past-papers/credentials` and make the file private (`chmod 600`):

   ```
   TCD_USERNAME=yourusername
   TCD_PASSWORD=your-local-web-access-password
   ```

   The `TCD_USERNAME` and `TCD_PASSWORD` environment variables override the file. The server sends them only to `https://www.tcd.ie` and refuses any other host.

2. Add the server to your MCP client. For Claude Code, using a release wheel:

   ```
   claude mcp add -s user tcd-past-papers -- uvx --from https://github.com/mbdalpha/tcd-past-papers-mcp/releases/download/v0.1.2/tcd_past_papers_mcp-0.1.2-py3-none-any.whl tcd-past-papers-mcp
   ```

   From a clone:

   ```
   git clone https://github.com/mbdalpha/tcd-past-papers-mcp
   claude mcp add -s user tcd-past-papers -- uv run --directory /path/to/tcd-past-papers-mcp tcd-past-papers-mcp
   ```

   Other clients (Claude Desktop, Cursor and so on) take the same command in their JSON config:

   ```json
   {
     "mcpServers": {
       "tcd-past-papers": {
         "command": "uv",
         "args": ["run", "--directory", "/path/to/tcd-past-papers-mcp", "tcd-past-papers-mcp"]
       }
     }
   }
   ```

3. Check that it works from the command line:

   ```
   uv run tcd-past-papers-mcp refresh                  # build the index, print a summary
   uv run tcd-past-papers-mcp search "compiler design"
   ```

## Tools

| Tool | What it does |
| --- | --- |
| `search_modules` | Find modules by code (`CSU33031`, `CSU3`), paper code or words from the name. Shows the years with papers online and any related codes. |
| `list_papers` | Lists every paper for a module, newest first, with ids. Papers filed under related codes are included too, for example `CS3071` (pre-2018) for `CSU33071`. |
| `read_paper` | Returns a paper's text page by page. Scanned PDFs come back as page images, and `images=true` forces images for diagrams and maths. |
| `save_papers` | Downloads PDFs, either a list of ids or every paper for a module, to `~/Downloads/tcd-past-papers/<module>/` or a folder you pick. |
| `list_subjects` | Subjects or scholarship courses, with module counts, per year. |
| `refresh_index` | Re-fetches the index pages. Otherwise the index refreshes once a week. |

A paper id is `<academic year>:<paper code>`, like `2023/24:CSU33031-2`. The academic year 2023/24 covers the exams sat in December 2023 and spring or summer 2024.

## How it works

The server reads the two landing pages (annual and scholarship) and follows the link to each year's page. It then parses the module tables (code, name, paper link) into a catalog, cached at `~/.cache/tcd-past-papers/catalog.json`. A full rebuild fetches about 30 pages and takes a few seconds. It caches downloaded PDFs under `~/.cache/tcd-past-papers/pdfs/`. Some rows have no link (MCQ papers, unpublished papers). The server keeps those in the catalog and marks them "listed but not published online", so an agent can tell "no exam" apart from "exam not online".

Related codes are modules whose most common name matches once it's normalised, so `COMPILER DESIGN I (MCQ) - not available` matches `Compiler Design 1`. The code numbers themselves aren't a reliable guide. CS3031 was Advanced Telecommunications, not the old code for CSU33031 Computer Networks.

| Environment variable | Default |
| --- | --- |
| `TCD_PAST_PAPERS_CREDENTIALS` | `~/.config/tcd-past-papers/credentials` |
| `TCD_PAST_PAPERS_CACHE` | `~/.cache/tcd-past-papers` |
| `TCD_PAST_PAPERS_DOWNLOADS` | `~/Downloads/tcd-past-papers` |
| `TCD_PAST_PAPERS_INDEX_MAX_AGE_HOURS` | `168` |

## Development

```
uv sync
uv run pytest            # offline: fixture HTML, a mock www.tcd.ie, generated PDFs
uv run ruff check . && uv run ruff format --check .
```

CI runs lint and tests on Linux, macOS and Windows, then builds the wheel and runs it in a clean environment. To release, bump the version with `uv version --bump patch`, commit, and push a matching tag (`git tag v0.1.1 && git push origin v0.1.1`). The release workflow runs CI again, checks that the tag matches the version, and publishes a GitHub release with the wheel and sdist attached.

## License

[GNU Affero General Public License v3.0](LICENSE) or (at your option) any later version. If you run a modified version as a network service, you have to offer its source to the people who use it.
