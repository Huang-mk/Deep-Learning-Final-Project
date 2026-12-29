"""Native PDF equation geometry, user corrections, Word and Writer output."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from scanstar.equations import extract_equations
from scanstar.fidelity import _candidate
from scanstar.layout import parse_page
from scanstar.preview import PROGRAM, render_docx
from scanstar.word import write_docx


def _sample(tmp_path):
    source = tmp_path/"formulas.pdf"
    canvas = Canvas(str(source), pagesize=(400, 440))
    canvas.drawString(60, 385, "The formula below is editable.")
    canvas.setFont("Helvetica", 12)
    canvas.drawString(180, 350, "E = mc")
    canvas.setFont("Helvetica", 8)
    canvas.drawString(218, 356, "2")
    canvas.setFont("Times-Roman", 13)
    canvas.drawString(180, 300, "x")
    canvas.drawString(192, 300, "= y")
    canvas.setFont("Times-Roman", 9)
    canvas.drawString(186.5, 296.5, "1")
    canvas.setFont("Helvetica", 12)
    canvas.drawString(158, 235, "f(x) = ")
    canvas.line(190, 238, 226, 238)
    canvas.drawCentredString(208, 242, "a + b")
    canvas.drawCentredString(208, 226, "d")
    canvas.drawString(50, 170, "Question = Sample")
    canvas.drawString(50, 135, "Use E = mc² in the next step.")
    canvas.save()
    return source, parse_page(source, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))


def test_equation_geometry_and_both_layouts(tmp_path):
    source, page = _sample(tmp_path)
    assert [b["text"] for b in page["blocks"] if b.get("equation")] == [
        "E = mc²", "x₁= y", "f(x)=(a+b)/(d)"]
    assert len(page["blocks"]) == 6
    assert not page.get("shapes")  # The fraction bar belongs to the formula.
    candidate = _candidate(page, source, 0)
    assert candidate and candidate["positioned"]
    for layout in (page, candidate):
        target = tmp_path/"formula.docx"
        write_docx([layout], target)
        doc = Document(target)
        xml = doc._element
        assert len(xml.xpath(".//m:oMath")) == 3
        assert xml.xpath(".//m:sSup/m:sup/m:r/m:t/text()") == ["2"]
        assert xml.xpath(".//m:sSub/m:sub/m:r/m:t/text()") == ["1"]
        assert xml.xpath(".//m:f/m:num/m:r/m:t/text()") == ["a+b"]
        assert xml.xpath(".//m:f/m:den/m:r/m:t/text()") == ["d"]
        assert len(xml.xpath(".//w:drawing")) == 1
        prose = "".join(p.text for p in doc.paragraphs)
        assert "Question = Sample" in prose and "Use E = mc² in the next step." in prose


def test_correction_never_restores_stale_math(tmp_path):
    _, page = _sample(tmp_path)
    formula = next(b for b in page["blocks"] if b.get("math_image"))
    assert Path(formula["math_image"]).is_file()
    formula.update(edited=True, text="Corrected value")
    target = tmp_path/"correction.docx"
    write_docx([page], target)
    xml = Document(target)._element
    assert "Corrected value" in xml.xml
    assert not xml.xpath(".//m:f") and not xml.xpath(".//w:drawing")


@pytest.mark.parametrize("script_y", [431, 421])
def test_fraction_does_not_drop_or_duplicate_shifted_glyph(tmp_path, script_y):
    source = tmp_path/"shifted.pdf"
    canvas = Canvas(str(source), pagesize=(400, 480))
    canvas.drawString(40, 460, "Adjacent text")
    canvas.setFont("Helvetica", 14)
    for x, y, value in [(40, 425, "x"), (54, 425, "="), (75, 437, "a"), (75, 415, "b")]:
        canvas.drawString(x, y, value)
    canvas.setFont("Helvetica", 9)
    canvas.drawString(47, script_y, "2")
    canvas.line(72, 429, 86, 429)
    canvas.save()

    page = parse_page(source, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))
    assert len(page["blocks"]) == 2
    formula = page["blocks"][1]
    assert formula.get("equation") and formula["type"] == "image"
    # The crop contains the shifted digit, including ink at its actual height.
    x, y, r, d = formula["bbox"]
    with Image.open(formula["image_path"]) as image:
        sx, sy = image.width/(r-x), image.height/(d-y)
        digit = image.crop(((47-x)*sx, (480-script_y-7-y)*sy,
                            (52-x)*sx, (480-script_y-y)*sy))
        assert digit.convert("L").getextrema()[0] < 100
    candidate = _candidate(page, source, 0)
    assert candidate and candidate["positioned"]
    for layout in (page, candidate):
        target = tmp_path/"shifted.docx"
        write_docx([layout], target)
        xml = Document(target)._element
        assert not xml.xpath(".//m:f")
        assert len(xml.xpath(".//w:drawing")) == 1
        assert "".join(xml.xpath(".//w:t/text()")) == "Adjacent text"


def test_pdf_text_rise_and_identifier(tmp_path):
    source = tmp_path/"rise.pdf"
    canvas = Canvas(str(source))
    text = canvas.beginText(120, 600)
    text.setFont("Helvetica", 14)
    text.textOut("z = x")
    text.setFont("Helvetica", 9)
    text.setRise(5)
    text.textOut("2")
    text.setRise(0)
    canvas.drawText(text)
    canvas.drawString(80, 540, "ID = 123")
    canvas.save()
    page = parse_page(source, 0, tmp_path, lambda _: [])
    assert [b["text"] for b in page["blocks"] if b.get("math")] == ["z = x²"]
    assert not page["blocks"][-1].get("equation")


def test_unmapped_operator_and_limits_kept_in_one_crop(tmp_path):
    def glyph(char, font, x, y):
        return dict(text=char, fontname=font, size=10, bbox=[x, y, x+6, y+10],
                    matrix=[1, 0, 0, 1, x, 100-y], y0=98-y)

    body = glyph("A", "Helvetica", 12, 4)
    chars = [body, glyph("f", "CMMI10", 20, 33), glyph("=", "CMR10", 28, 33),
             glyph("i", "CMMI7", 40, 46), glyph("x", "CMMI10", 56, 33),
             glyph("i", "CMMI7", 62, 36)]
    operator = dict(text="(cid:88)", fontname="CMEX10", x0=38, x1=50, top=27, bottom=37, size=10)
    page = SimpleNamespace(chars=chars+[operator], rotation=0, lines=[], rects=[], cropbox=(0, 0, 120, 120))
    remaining, equations = extract_equations(chars, page, list, Image.new("RGB", (120, 120)).crop, tmp_path)
    assert remaining == [body]
    assert len(equations) == 1 and equations[0]["type"] == "image"
    assert equations[0]["bbox"] == [19, 26, 69, 57]


@pytest.mark.skipif(not (PROGRAM/"soffice").is_file(), reason="Local Writer required")
def test_preview_renders_math_without_math_module(tmp_path):
    _, page = _sample(tmp_path)
    target = tmp_path/"preview.docx"
    write_docx([page], target)
    assert render_docx(target, [page]) == []


def test_symbol_heavy_page_keeps_positioning_and_prose(tmp_path):
    source = tmp_path/"derivation.pdf"
    c = Canvas(str(source))
    c.drawString(70, 760, "The body text should remain available for editing.")
    c.drawString(210, 720, "E = mc")
    for k in range(5):
        c.setFont("Helvetica", 11)
        c.drawString(60, 650-24*k, "Terms")
        c.setFont("Symbol", 11)
        c.drawString(94, 650-24*k, "αβγδε")
    c.save()
    page = parse_page(source, 0, tmp_path, lambda _: pytest.fail("unexpected OCR"))
    assert sum("αβγδε" in b["text"] for b in page["blocks"]) == 5
    candidate = _candidate(page, source, 0)
    assert candidate and candidate["positioned"]
    assert candidate["special_count"] >= 25
    assert any(b["text"].startswith("The body text") for b in candidate["blocks"])
    assert any(b.get("math") for b in candidate["blocks"])
