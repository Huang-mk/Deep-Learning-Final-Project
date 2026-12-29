"""Exercise native vectors in both the reading-flow and page-positioned exports."""
import json

import pypdfium2 as pdfium
import pytest
from docx import Document
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from scanstar import fidelity, layout, preview, shapes, word


def _sample(tmp_path):
    src = tmp_path/"layers.pdf"
    c = Canvas(str(src), pagesize=(500, 600))
    c.setFillColorRGB(.2, .4, .6)
    c.rect(25, 475, 410, 75, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(45, 505, "Editable title")
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 12)
    c.drawString(45, 420, "A paragraph on the original page.")
    c.saveState()
    c.translate(25, 160)
    c.scale(2, 2)
    c.setLineWidth(1.5)
    c.setStrokeColorRGB(.8, .4, .2)
    c.line(0, 0, 80, 40)
    c.restoreState()
    c.setFillColorRGB(.8, .4, .2)
    c.setFillAlpha(.5)
    c.circle(392, 514, 25, fill=1, stroke=0)
    c.save()
    return src


def test_vector_layers_and_text_edits(tmp_path):
    src = _sample(tmp_path)
    page = layout.parse_page(src, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))
    # The job state remains serializable. Shape objects stay out of reading order.
    json.dumps(page)
    assert len(page["blocks"]) == 2
    title, body = page["blocks"]
    assert title.get("over_art") and not body.get("over_art")
    title.update(text="Revised title", edited=True, source_text=title["text"])
    alt = fidelity._candidate(page, src, 0)
    for i, model in enumerate((page, alt)):
        target = tmp_path/f"drawings{i}.docx"
        word.write_docx([model], target)
        doc = Document(target)
        xml = doc._element
        text = "".join(p.text for p in doc.paragraphs)
        assert text.count("Revised title") == 1 and "Editable title" not in text
        assert xml.xpath(".//wp:anchor/@behindDoc") == ["1", "1", "1"]
        assert len(set(xml.xpath(".//wp:docPr/@id"))) == 3
        assert xml.xpath(".//a:prstGeom/@prst") == ["rect", "line"]
        assert len(xml.xpath(".//a:cubicBezTo")) == 4
        assert xml.xpath(".//a:xfrm/@flipV")[1] == "1"
        assert xml.xpath(".//a:ln/@w")[1] == str(3*12700)
        assert xml.xpath(".//a:srgbClr/@val") == ["336699", "CC6633", "CC6633"]
        assert int(xml.xpath(".//a:alpha/@val")[0]) == pytest.approx(50000, abs=200)
        assert not xml.xpath(".//a:blip")
        assert "FFFFFF" in xml.xpath(".//w:rPr/w:color/@w:val")


def test_paint_order_grid_exclusion_and_picture(tmp_path):
    src = tmp_path/"mixed.pdf"
    c = Canvas(str(src), pagesize=(500, 600))
    c.drawString(50, 540, "Label behind an overlay")
    c.setFillColorRGB(.2, .4, .6)
    c.rect(64, 540, 12, 6, fill=1, stroke=0)
    c.drawImage(ImageReader(Image.new("RGB", (160, 100), "teal")), 300, 325, 80, 50)
    c.rect(50, 110, 220, 70, fill=1, stroke=0)
    c.line(50, 120, 270, 120)
    c.line(55, 70, 90, 70)
    c.save()
    reserved = [(50, 420, 270, 490), (50, 516, 95, 544)]
    shape, = shapes.extract(src, 0, reserved)
    assert shape["vector"]["front"]
    first, photo = shapes.extract(src, 0, reserved, include_images=True)
    assert first == shape
    assert photo["bbox"] == [300, 225, 380, 275]
    assert Image.open(photo["image_path"]).convert("RGB").getpixel((10, 10)) == (0, 128, 128)


def test_non_grid_marks_survive_inside_a_shaded_table(tmp_path):
    src = tmp_path/"ticks.pdf"
    c = Canvas(str(src), pagesize=(400, 400))
    c.drawString(50, 360, "Approved items")
    c.setFillColorRGB(.8, .9, 1)
    c.rect(200, 180, 140, 90, fill=1, stroke=0)
    c.setFillColorRGB(0, 0, 0)
    c.lines([(50, y, 340, y) for y in (180, 225, 270)]
            + [(x, 180, x, 270) for x in (50, 200, 340)])
    c.drawString(60, 244, "Signed")
    c.drawString(60, 198, "Rejected")
    c.setStrokeColorRGB(0, .6, .2)
    c.setLineWidth(2)
    tick = c.beginPath()
    tick.moveTo(232, 246)
    tick.lineTo(238, 239)
    tick.lineTo(248, 255)
    c.drawPath(tick)
    c.circle(240, 247, 15)
    c.line(200, 225, 340, 180)
    c.save()
    page = layout.parse_page(src, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))
    assert [b["vector"]["kind"] for b in page["shapes"]] == ["custom", "custom", "line"]
    for model in (page, fidelity._candidate(page, src, 0)):
        out = tmp_path/"ticks.docx"
        word.write_docx([model], out)
        doc = Document(out)
        grid, = doc.tables
        assert grid.cell(0, 1)._tc.xpath("./w:tcPr/w:shd/@w:fill") == ["CCE6FF"]
        assert doc._element.xpath(".//wp:anchor/@behindDoc") == ["0", "0", "0"]
        assert doc._element.xpath(".//a:prstGeom/@prst") == ["line"]
        assert len(doc._element.xpath(".//a:cubicBezTo")) == 4
        assert len(doc._element.xpath(".//a:lnTo")) == 2


def test_cropped_region_excludes_all_paint_not_just_grid_rules(tmp_path):
    src = tmp_path/"crop.pdf"
    c = Canvas(str(src), pagesize=(400, 400))
    c.rect(15, 310, 140, 40, fill=1, stroke=0)
    c.line(100, 125, 120, 142)
    c.circle(150, 145, 12)
    c.drawImage(ImageReader(Image.new("RGB", (60, 80), "purple")), 180, 130, 30, 40)
    c.save()
    kept, = shapes.extract(src, 0, cropped=[(90, 220, 225, 280)], include_images=True)
    assert kept["vector"]["kind"] == "rect"


def test_photo_and_vector_are_each_emitted_once(tmp_path):
    src = tmp_path/"photo.pdf"
    c = Canvas(str(src), pagesize=(500, 600))
    c.drawString(50, 520, "Image and editable background")
    c.setFillColorRGB(.1, .2, .3)
    c.rect(50, 450, 350, 22, fill=1, stroke=0)
    c.drawImage(ImageReader(Image.new("RGB", (60, 80), "purple")), 100, 200, 30, 40)
    c.save()
    page = layout.parse_page(src, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))
    for model in (page, fidelity._candidate(page, src, 0)):
        target = tmp_path/"mixed.docx"
        word.write_docx([model], target)
        xml = Document(target)._element
        assert len(xml.xpath(".//a:blip")) == 1
        assert len(xml.xpath(".//a:prstGeom[@prst='rect']/ancestor::wp:anchor")) >= 1
        assert len(xml.xpath(".//w:drawing")) == 2


def test_partial_clip_leaves_entire_drawing_to_fallback(tmp_path):
    src = tmp_path/"clipped.pdf"
    c = Canvas(str(src))
    c.rect(50, 40, 300, 200)
    path = c.beginPath()
    path.rect(40, 200, 50, 100)
    c.clipPath(path, stroke=0)
    c.rect(36, 150, 100, 200, fill=1)
    c.save()
    assert shapes.extract(src, 0) == []


def test_reused_form_uses_each_parent_transform(tmp_path):
    src = tmp_path/"nested.pdf"
    c = Canvas(str(src), pagesize=(500, 600))
    c.beginForm("panel", 0, 0, 150, 50)
    c.setFillColorRGB(.1, .2, .4)
    c.rect(0, 0, 150, 50, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.drawString(10, 15, "Section")
    c.endForm()
    for x, y, scale in [(30, 500, 1), (80, 180, 2)]:
        c.saveState()
        c.translate(x, y)
        c.scale(scale, scale)
        c.doForm("panel")
        c.restoreState()
    c.save()
    layers = shapes.extract(src, 0)
    assert [b["bbox"] for b in layers] == [[30, 50, 180, 100], [80, 320, 380, 420]]
    assert all(not b["vector"]["front"] for b in layers)


@pytest.mark.skipif(not (preview.PROGRAM/"soffice").is_file(), reason="Requires bundled Writer")
def test_rendered_shape_geometry(tmp_path):
    src = _sample(tmp_path)
    page = layout.parse_page(src, 0, tmp_path, lambda _: pytest.fail("Unexpected OCR"))
    fixed = fidelity._candidate(page, src, 0)
    target = tmp_path/"layers.docx"
    word.write_docx([fixed], target)
    assert preview.render_docx(target, [fixed]) == []
    with pdfium.PdfDocument(src) as original, pdfium.PdfDocument(target.with_suffix(".pdf")) as result:
        assert len(result) == 1
        edge, _, loss = fidelity._measure(original[0], result[0])
        assert edge > .84 and loss < .075
