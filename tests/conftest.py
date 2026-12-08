import httpx

from tcd_past_papers_mcp import parse


def make_pdf(pages: list[str]) -> bytes:
    """A small valid PDF with one line of Helvetica text per page."""
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    font = 3
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        content = len(objs)
        objs.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
            b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (content, font)
        )
        kids.append(len(objs))
    objs[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


ANNUAL_LANDING = """
<a href="https://www.tcd.ie/academicregistry/exams/past-papers/2526/">2025/26</a>
<a href="https://www.tcd.ie/academicregistry/exams/past-papers/annual-1213/">2012/13</a>
<a href="https://www.tcd.ie/academicregistry/exams/past-papers/scholarship/">Scholarship</a>
"""

YEAR_2526 = """
<h2>Module Prefix</h2><ul><li><a href="#Computer Science">CS Computer Science</a></li></ul>
<h2><a name="Computer Science" id="Computer Science">CS CSU ST STU Modules, 2025/26</a></h2>
<h3>Semester 1</h3>
<table>
  <tr><th>Module code</th><th>Module name</th><th>Paper code</th></tr>
  <tr><td>CSU33031</td><td>COMPUTER NETWORKS</td>
      <td><a href="../../assets/local/Past Papers 202526/CS/Semester 1/CSU33031-1 14_11_25.pdf">CSU33031-1</a></td></tr>
  <tr><td>CSU33012</td><td>SOFTWARE ENGINEERING - MCQ</td><td>CSU33012-1</td></tr>
</table>
<h3>Semester 2</h3>
<table>
  <tr><td>CSU33071</td><td>COMPILER DESIGN I</td>
      <td><a href="../../assets/local/x/CSU33071-1.pdf">CSU33071-1</a>
          <a href="../../assets/local/x/CSU33071-2.PDF">CSU33071-2</a></td></tr>
</table>
"""

YEAR_1213 = """
<h2>Computer Science 2012/13</h2>
<table>
  <tr><td>CS3071</td><td>COMPILER DESIGN I (MCQ) - not available</td>
      <td><a href="../../assets/local/past-papers2013/CS/CS30711.pdf">CS30711</a></td></tr>
</table>
"""

SCHOL_LANDING = """
<a href="https://www.tcd.ie/academicregistry/exams/past-papers/scholarship-2526/index.php">
  Foundation Scholarship 2025-2026</a>
<a href="../scholarship-1213/">Foundation Scholarship 2012-2013</a>
"""

SCHOL_2526 = """
<table>
  <tr><td colspan="2"><h2>Computer    Science 2025/26 </h2></td></tr>
  <tr><td>CS: MATHEMATICS AND STATISTICS</td><td><a href="../../assets/local/schols2026/XSCH3071.pdf">3071</a></td></tr>
</table>
"""

NETWORKS_PDF = "https://www.tcd.ie/academicregistry/exams/assets/local/Past%20Papers%20202526/CS/Semester%201/CSU33031-1%2014_11_25.pdf"
SCANNED_PDF = "https://www.tcd.ie/academicregistry/exams/assets/local/past-papers2013/CS/CS30711.pdf"

PAGES: dict[str, str | bytes] = {
    parse.ANNUAL_URL: ANNUAL_LANDING,
    parse.SCHOLARSHIP_URL: SCHOL_LANDING,
    parse.ROOT + "2526/": YEAR_2526,
    parse.ROOT + "annual-1213/": YEAR_1213,
    parse.ROOT + "scholarship-2526/index.php": SCHOL_2526,
    NETWORKS_PDF: make_pdf(["Question 1: explain TCP congestion control in detail. " * 3, "Question 2: routing. " * 8]),
    SCANNED_PDF: make_pdf(["", "", ""]),
}


def mock_site(seen: list[httpx.Request] | None = None, password: str = "p") -> httpx.MockTransport:
    """www.tcd.ie behind Basic auth for user 'u' with the given password."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.headers.get("authorization") != httpx.BasicAuth("u", password)._auth_header:
            return httpx.Response(401)
        body = PAGES.get(str(request.url))
        if body is None:
            return httpx.Response(404)
        if isinstance(body, bytes):
            return httpx.Response(200, content=body, headers={"content-type": "application/pdf"})
        return httpx.Response(200, text=body)

    return httpx.MockTransport(handler)
