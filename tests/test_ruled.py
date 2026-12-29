"""A synthetic single-page profile. No personal samples are needed."""
import pdfplumber
import pytest
from docx import Document
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from scanstar.layout import parse_page
from scanstar.preview import PROGRAM, SYSTEM_PROGRAM, render_docx
from scanstar.word import write_docx


def profile(tmp_path):
    src = tmp_path / "profile.pdf"
    c = Canvas(str(src), pagesize=(600, 800))
    c.setFont("Helvetica-Bold", 26)
    c.drawString(45, 748, "Profile")
    c.drawImage(ImageReader(Image.new("RGB", (180, 240), "teal")), 476, 613, 84, 112)
    c.setStrokeColorRGB(.15, .3, .6)
    c.line(39, 38, 39, 718)
    for y, label in [(700, "Details"), (590, "Projects"), (115, "Results")]:
        c.setFillColorRGB(.15, .3, .6)
        c.rect(32, y-4, 100, 18, fill=1, stroke=0)
        c.line(39, y-4, 565 if y < 700 else 460, y-4)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(48, y, label)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 11)
    for i in range(3):
        c.drawString(55, 674-19*i, f"Left field {i}")
        c.drawString(257, 673-19*i, f"Right field {i}")
    c.drawString(55, 560, "Prototype")
    c.drawString(455, 560, "2025-2026")
    for i in range(22):
        c.drawString(55, 538-18*i, f"Line {i} of a description with enough words to fill more than half the page width.")
    c.drawString(55, 88, "Final line")
    c.save()
    return parse_page(src, 0, tmp_path, lambda _: pytest.fail("Unnecessary OCR"))


def test_ruled_fields_and_edits(tmp_path):
    page = profile(tmp_path)
    blocks = page["blocks"]
    assert [b["text"] for b in blocks[:4]] == ["Profile", "Details", "Left field 0", "Right field 0"]
    assert [b["text"] for b in blocks if b.get("on_color")] == ["Details", "Projects", "Results"]
    assert len([b for b in blocks if b["type"] == "image"]) == 1
    assert all((b["bbox"][2]-b["bbox"][0])*(b["bbox"][3]-b["bbox"][1]) < 600*800*.1
               for b in page["artwork"])
    blocks[1]["text"] = "Updated contact details"
    blocks[2]["text"] = "Corrected"
    out = tmp_path / "edited.docx"
    write_docx([page], out)
    doc = Document(out)
    lines = [p.text for p in doc.paragraphs]
    assert "Corrected\tRight field 0" in lines
    assert "Prototype\t2025-2026" in lines
    assert "Updated contact details" in lines and "Details" not in lines
    assert doc.paragraphs[1]._p.xpath(".//w:shd/@w:fill") == [blocks[1]["on_color"]]
    assert not doc.inline_shapes and not doc.tables
    assert len(doc._element.xpath(".//wp:anchor")) == len(page["artwork"])+1
    assert len(doc._element.xpath('.//a:prstGeom[@prst="line"]')) == 4
    assert len(doc._element.xpath(".//a:blip")) == 1  # just the photo


def test_rules_do_not_override_columns(tmp_path):
    src = tmp_path / "columns.pdf"
    c = Canvas(str(src), pagesize=(600, 800))
    for y in (700, 350):
        c.setFillColorRGB(.15, .3, .6)
        c.rect(35, y, 530, 18, fill=1, stroke=0)
        c.setFillColorRGB(1, 1, 1)
        c.drawString(50, y+4, "A heading spanning the full width of two columns in a report")
        c.setFillColorRGB(0, 0, 0)
        for i in range(6):
            for x in (55, 325):
                c.drawString(x, y-25-i*20, "A line of ordinary column text.")
    c.save()
    page = parse_page(src, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))
    assert "artwork" not in page
    assert {b["column"] for b in page["blocks"] if "column" in b} == {0, 1}


@pytest.mark.skipif(not any((p/"soffice").is_file() for p in (PROGRAM, SYSTEM_PROGRAM)),
                    reason="Requires Writer to measure the actual exported layout")
@pytest.mark.parametrize("edit", [False, True])
def test_ruled_preview(tmp_path, edit):
    page = profile(tmp_path)
    if edit:
        line = next(b for b in page["blocks"] if b["text"].startswith("Line 0 "))
        line["text"] += "\nExtra line after a correction"
    out = tmp_path / "rendered.docx"
    write_docx([page], out)
    assert render_docx(out, [page]) == []
    with pdfplumber.open(out.with_suffix(".pdf")) as pdf:
        assert len(pdf.pages) == 1
        p = pdf.pages[0]
        words = p.extract_words()
        for label, x, y in [("Details", 48, 100), ("Projects", 48, 210), ("Results", 48, 700 if edit else 685),
                            ("Prototype", 55, 240), ("2025-2026", 455, 240)]:
            word, = [v for v in words if v["text"] == label]
            assert abs(word["x0"] - x) < 2 and abs(word["bottom"] - y) < 5
            if x == 48:
                assert any(rect["fill"] and abs(rect["width"]-100)<1 and abs(rect["top"]-(y-14))<2
                           for rect in p.rects + p.curves)
                assert any(edge["width"] > 400 and abs(edge["top"]-(y+4))<2 for edge in p.edges)
        photo, = [im for im in p.images if abs(im["width"]-84) < 1]
        assert abs(photo["top"]-75) < 1 and abs(photo["x0"]-476) < 1
