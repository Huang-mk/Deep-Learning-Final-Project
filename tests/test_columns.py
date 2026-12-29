"""Verify shared spacing without replacing Word columns with locked objects."""
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
import pdfplumber
import pytest

from scanstar.layout import parse_page
from scanstar.preview import PROGRAM, SYSTEM_PROGRAM, render_docx
from scanstar.word import write_docx


def test_shared_gap_and_intentional_stagger(tmp_path):
    def row(label, x, y, size, column=None):
        b = dict(type="heading", level=2, text=label, bbox=[x,y,x+90,y+size],
                 style={"font":"Arial","size":size})
        if column is not None:
            b["column"] = column
        return b

    page = dict(width=600, height=800,
                blocks=[row("Overview", 46, 66, 20), row("First", 46, 128, 14, 0),
                        row("Second", 333, 143, 14, 1)])
    target = tmp_path/"stagger.docx"
    write_docx([page], target)
    doc = Document(target)
    titles = [p for p in doc.paragraphs if p.text.strip()]
    assert [p.text for p in titles] == ["Overview", "First", "Second"]
    assert titles[0].paragraph_format.space_after.pt > 0
    assert titles[1].paragraph_format.space_before.pt == 0
    assert 10 <= titles[2].paragraph_format.space_before.pt <= 15
    titles[1].add_run(" updated")
    doc.save(target)
    reopened = Document(target)
    assert "First updated" in [p.text for p in reopened.paragraphs]
    assert any(s._sectPr.find(qn("w:cols")).get(qn("w:num")) == "2"
               for s in reopened.sections)
    assert reopened._element.xpath('.//w:br[@w:type="column"]')
    assert not reopened.tables


def test_repeated_headers_do_not_leave_an_empty_column(tmp_path):
    pages = []
    for region in ("North", "South"):
        blocks = []
        for n, key in enumerate(("Company Department", "Confidential Project")):
            y = 23+n*22
            for side, x, text in ((0,42,key), (1,355,region+" "+key)):
                blocks.append(dict(type="text", text=text, column=side, bbox=[x,y,x+150,y+11]))
        blocks.append(dict(type="text", text="Main body", bbox=[42,125,550,137]))
        pages.append(dict(width=600, height=800, blocks=blocks))
    target = tmp_path/"headers.docx"
    write_docx(pages, target)
    doc = Document(target)
    assert doc.sections[0].header.paragraphs[0].text == "Company Department"
    assert [p.text for p in doc.paragraphs if p.text] == [
        "North Company Department", "North Confidential Project", "Main body",
        "South Company Department", "South Confidential Project", "Main body"]


@pytest.mark.skipif(not any((p/"soffice").is_file() for p in (PROGRAM, SYSTEM_PROGRAM)),
                    reason="LibreOffice is required for measuring the rendered headings")
def test_rendered_column_headings(tmp_path):
    src = Path(__file__).resolve().parents[1]/"reports/blind/street.pdf"
    def no_ocr(*args):
        pytest.fail("Native column conversion must not require an OCR model")

    page = parse_page(src, 0, tmp_path, no_ocr)
    target = tmp_path/"two_columns.docx"
    write_docx([page], target)
    assert not render_docx(target,[page])

    def positions(pdf):
        with pdfplumber.open(pdf) as doc:
            assert len(doc.pages)==1
            words = {w["text"]:w["top"] for w in doc.pages[0].extract_words()}
            return [words[t] for t in ("桥头的石阶", "巷尾的木窗")]

    original, result = positions(src), positions(target.with_suffix(".pdf"))
    assert abs(result[0] - result[1]) <= 2
    assert max(abs(a-b) for a,b in zip(original,result)) <= 8

