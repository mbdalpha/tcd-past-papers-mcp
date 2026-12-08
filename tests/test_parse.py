import asyncio

import pytest
from conftest import ANNUAL_LANDING, SCHOL_2526, SCHOL_LANDING, YEAR_1213, YEAR_2526, mock_site

from tcd_past_papers_mcp import parse
from tcd_past_papers_mcp.catalog import Catalog, Fetcher, FetchError, Store, build_catalog, norm_name
from tcd_past_papers_mcp.config import Credentials


def test_annual_rows():
    papers = parse.parse_annual(YEAR_2526, parse.ROOT + "2526/", "2025/26")
    by_code = {p.paper_code: p for p in papers}
    net = by_code["CSU33031-1"]
    assert net.subject == "Computer Science"
    assert net.sitting == "Semester 1"
    assert net.url == (
        "https://www.tcd.ie/academicregistry/exams/assets/local/Past%20Papers%20202526/CS/"
        "Semester%201/CSU33031-1%2014_11_25.pdf"
    )
    assert by_code["CSU33012-1"].url is None  # listed, not published
    assert {"CSU33071-1", "CSU33071-2"} <= set(by_code)
    assert by_code["CSU33071-2"].sitting == "Semester 2"


def test_old_page_and_scholarship():
    old = parse.parse_annual(YEAR_1213, parse.ROOT + "annual-1213/", "2012/13")
    assert [(p.subject, p.module_code, p.sitting) for p in old] == [("Computer Science", "CS3071", "")]
    sch = parse.parse_scholarship(SCHOL_2526, parse.ROOT + "scholarship-2526/index.php", "2025/26")
    assert [(p.subject, p.module_code, p.kind) for p in sch] == [("Computer Science", "XSCH3071", "scholarship")]


def test_landing_pages():
    assert [(link.year, link.kind) for link in parse.annual_pages(ANNUAL_LANDING)] == [
        ("2025/26", "annual"),
        ("2012/13", "annual"),
    ]
    links = parse.scholarship_pages(SCHOL_LANDING)
    assert [link.year for link in links] == ["2025/26", "2012/13"]
    assert links[1].url == parse.ROOT + "scholarship-1213/"


@pytest.mark.parametrize(
    ("text", "year"),
    [
        ("annual-1819", "2018/19"),
        ("annual-2021", "2020/21"),
        ("annual-2021-22", "2021/22"),
        ("2526", "2025/26"),
        ("Foundation Scholarship 2012-2013", "2012/13"),
        ("annual", None),
    ],
)
def test_year_label(text, year):
    assert parse.year_label(text) == year


def test_decode_mixed_bytes():
    assert parse.decode("café\n".encode() + b"caf\xe9") == "café\ncafé"


def test_names_and_related():
    assert norm_name("COMPILER DESIGN I (MCQ) - not available") == norm_name("Compiler Design 1")
    papers = parse.parse_annual(YEAR_2526, parse.ROOT + "2526/", "2025/26") + parse.parse_annual(
        YEAR_1213, parse.ROOT + "annual-1213/", "2012/13"
    )
    cat = Catalog(papers, 0)
    assert cat.related("CSU33071") == ["CS3071"]
    assert {m.code for m in cat.search("compiler design")} == {"CS3071", "CSU33071"}
    assert cat.search("CSU33031")[0].code == "CSU33031"
    assert cat.find_paper("2025/26:CSU33031-1").module_code == "CSU33031"


def test_build_catalog_and_cache(tmp_path):
    seen = []
    fetcher = Fetcher(Credentials("u", "p"), transport=mock_site(seen))
    cat = asyncio.run(Store(fetcher, cache_dir=tmp_path).catalog())
    assert {"CSU33031", "CS3071", "XSCH3071"} <= set(cat.modules)
    assert any("scholarship 2012/13" in e for e in cat.errors)  # that page 404s
    assert all(r.url.host == "www.tcd.ie" for r in seen)
    seen.clear()  # a second store reads the cached file without fetching
    again = asyncio.run(Store(fetcher, cache_dir=tmp_path).catalog())
    assert len(again.papers) == len(cat.papers)
    assert not seen


def test_bad_credentials_and_foreign_hosts():
    fetcher = Fetcher(Credentials("u", "wrong"), transport=mock_site())
    with pytest.raises(FetchError, match="401"):
        asyncio.run(build_catalog(fetcher))
    with pytest.raises(FetchError, match="only https://www.tcd.ie"):
        asyncio.run(fetcher.get("https://example.com/x.pdf"))
    with pytest.raises(FetchError, match="only https://www.tcd.ie"):
        asyncio.run(fetcher.get("http://www.tcd.ie/x.pdf"))


def test_credentials_repr_hides_password():
    assert "secret" not in repr(Credentials("u", "secret"))
