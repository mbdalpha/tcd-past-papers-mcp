import asyncio

import pytest
from conftest import mock_site
from mcp.server.mcpserver.exceptions import ToolError

from tcd_past_papers_mcp import server as server_mod
from tcd_past_papers_mcp.catalog import Fetcher, Store
from tcd_past_papers_mcp.config import Credentials


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setattr(server_mod, "DOWNLOAD_DIR", tmp_path / "downloads")
    store = Store(Fetcher(Credentials("u", "p"), transport=mock_site()), cache_dir=tmp_path / "cache")
    mcp = server_mod.build_server(store)

    def run(name, **args):
        return asyncio.run(mcp.call_tool(name, args)).content

    return run


def text(content) -> str:
    return "\n".join(c.text for c in content if c.type == "text")


def test_search_and_list(call):
    assert "CSU33031" in text(call("search_modules", query="computer networks"))
    out = text(call("list_papers", module="CSU33071"))
    assert "id=2025/26:CSU33071-1" in out
    assert "CS3071" in out  # related code included
    assert "not published" in text(call("list_papers", module="CSU33012"))


def test_read_text_paper(call):
    out = call("read_paper", paper="2025/26:CSU33031-1")
    assert [c.type for c in out] == ["text"]
    assert "TCP congestion control" in out[0].text
    assert "page 2/2" in out[0].text


def test_scanned_paper_comes_back_as_images(call):
    out = call("read_paper", paper="2012/13:CS30711", pages="1-2")
    assert [c.type for c in out] == ["text", "text", "image", "text", "image"]
    assert "no text layer" in out[0].text


def test_errors(call):
    with pytest.raises(ToolError, match="Unknown paper"):
        call("read_paper", paper="nope")
    with pytest.raises(ToolError, match="only https://www.tcd.ie"):
        call("read_paper", paper="https://example.com/x.pdf")
    with pytest.raises(ToolError, match="not published"):
        call("read_paper", paper="2025/26:CSU33012-1")


def test_save_papers(call, tmp_path):
    out = text(call("save_papers", papers=["2025/26:CSU33031-1"]))
    saved = tmp_path / "downloads" / "CSU33031" / "2025-26_CSU33031-1.pdf"
    assert str(saved) in out
    assert saved.read_bytes().startswith(b"%PDF")
