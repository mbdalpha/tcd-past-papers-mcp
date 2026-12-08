import pytest
from conftest import make_pdf

from tcd_past_papers_mcp import pdf


def test_parse_pages():
    assert pdf.parse_pages("1-3,5", 10) == [1, 2, 3, 5]
    assert pdf.parse_pages("8-", 10) == [8, 9, 10]
    assert pdf.parse_pages(None, 3) == [1, 2, 3]
    with pytest.raises(ValueError):
        pdf.parse_pages("20", 3)
    with pytest.raises(ValueError):
        pdf.parse_pages("x", 3)


def test_extract_text():
    data = make_pdf(["Question 1: define a monoid. " * 6, "Question 2: prove it. " * 6])
    out = pdf.extract_text(data, "2")
    assert out.page_count == 2
    assert not out.scanned
    assert [n for n, _ in out.pages] == [2]
    assert "Question 2" in out.pages[0][1]


def test_blank_pdf_counts_as_scan_and_renders():
    data = make_pdf(["", ""])
    assert pdf.extract_text(data).scanned
    count, shots = pdf.render_pages(data, None, dpi=30)
    assert count == 2
    assert [n for n, _ in shots] == [1, 2]
    assert all(png.startswith(b"\x89PNG") for _, png in shots)
