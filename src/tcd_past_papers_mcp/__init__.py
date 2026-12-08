"""MCP server for Trinity College Dublin past exam papers."""

import argparse
import asyncio
import logging
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tcd-past-papers-mcp", description=__doc__)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="run the MCP server on stdio (default)")
    sub.add_parser("refresh", help="rebuild the cached index and print a summary")
    s = sub.add_parser("search", help="search modules from the command line")
    s.add_argument("query")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)

    from .catalog import Fetcher, Store

    store = Store(Fetcher())
    if args.cmd in (None, "serve"):
        from .server import build_server

        build_server(store).run("stdio")
        return 0
    return asyncio.run(_cli(store, args))


async def _cli(store, args) -> int:
    from .catalog import FetchError
    from .config import CredentialsError

    try:
        cat = await store.catalog(refresh=args.cmd == "refresh")
    except (FetchError, CredentialsError) as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        await store.fetcher.aclose()
    if args.cmd == "refresh":
        print(f"{len(cat.papers)} papers, {len(cat.modules)} modules, years {', '.join(cat.years())}")
        for e in cat.errors:
            print("error:", e)
    else:
        for m in cat.search(args.query)[:20]:
            print(
                m.code,
                "|",
                " / ".join(m.names[:2]),
                "|",
                ", ".join(m.years),
                "| related:",
                ", ".join(cat.related(m.code)),
            )
    return 0
