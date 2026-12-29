"""Small deterministic fixtures exercising real PDF extraction and DOCX edits."""
from pathlib import Path

import pytest
from docx import Document
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from scanstar.layout import parse_image, parse_page
from scanstar.preview import PROGRAM, _check, render_docx
from scanstar.word import write_docx


def no_ocr(_):
    pytest.fail("native PDF should not require OCR")


def line(text, box, confidence=.98, **args):
    return dict(text=text, bbox=box, confidence=confidence, **args)


def test_native_editable_and_page_headers(tmp_path):
    src = tmp_path/"native.pdf"
    c = Canvas(str(src))
    for i in (1, 2):
        c.setFont("Helvetica", 9)
        c.drawString(54, 808, "Document Processing")
        c.drawCentredString(298, 30, str(i))
        c.setFont("Helvetica-Bold", 20)
        c.setFillColorRGB(.2, .4, .8)
        c.drawString(54, 734, "Project results")
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 12)
        c.drawString(54, 700, "The first sentence is sufficiently long to wrap naturally to the next line when editing")
        c.drawString(54, 685, "this sentence.")
        c.drawString(54, 650, "Change me")
        c.showPage()
    c.save()
    pages = [parse_page(src, i, tmp_path, no_ocr) for i in range(2)]
    for p in pages:
        last = next(b for b in p["blocks"] if b["text"] == "Change me")
        last["text"] = "已校对 ✓"
    out = tmp_path/"edited.docx"
    write_docx(pages, out)
    doc = Document(out)
    texts = [p.text for p in doc.paragraphs]
    assert doc.sections[0].header.paragraphs[0].text == "Document Processing"
    assert doc.sections[1].footer.paragraphs[0].text == "2"
    assert "已校对 ✓" in texts and "Change me" not in texts
    assert any("editing this sentence." in t for t in texts)
    title = next(p for p in doc.paragraphs if p.text == "Project results")
    assert title.style.name.startswith("Heading")
    assert title.runs[0].bold
    assert str(title.runs[0].font.color.rgb) == "3366CC"


def test_native_table_merges_and_edits(tmp_path):
    src = tmp_path/"table.pdf"
    c = Canvas(str(src))
    c.setStrokeColorRGB(.25,.5,.75)
    for y in (600, 625, 650, 675):
        c.line(50, y, 350, y)
    for x in (50, 350):
        c.line(x, 600, x, 675)
    c.line(200, 600, 200, 650)
    c.setFillColorRGB(.2,.4,.8)
    c.drawString(60, 660, "Quarter 1")
    c.setFillColorRGB(0,0,0)
    c.drawString(60, 635, "Name")
    c.drawString(215, 635, "Sales")
    c.drawString(60, 610, "Test")
    c.drawString(215, 610, "123.00")
    c.save()
    p = parse_page(src, 0, tmp_path, no_ocr)
    assert len(p["blocks"]) == 1
    t = p["blocks"][0]
    assert t["type"] == "table" and t["merges"] == [[0, 0, 0, 1]]
    assert t["text"] == "Quarter 1\t\nName\tSales\nTest\t123.00"
    t["text"] = t["text"].replace("123.00", "124.50")
    out = tmp_path/"editable.docx"
    write_docx([p], out)
    doc = Document(out)
    table = doc.tables[0]
    assert table.cell(0,0)._tc is table.cell(0,1)._tc
    assert 'w:color="4080BF"' in table._tbl.xml
    assert str(table.cell(0,0).paragraphs[0].runs[0].font.color.rgb) == "3366CC"
    assert table.rows[0].height.pt == pytest.approx(25)
    assert table.cell(2,1).text == "124.50"
    table.add_row().cells[0].text = "New"
    doc.save(out)
    assert Document(out).tables[0].cell(3,0).text == "New"


def test_two_columns_are_not_interleaved(tmp_path):
    src = tmp_path/"two_column.pdf"
    c = Canvas(str(src))
    c.setFont("Helvetica-Bold", 22)
    c.drawCentredString(297, 780, "Review of document structure")
    c.setFont("Times-Roman", 11)
    for k in range(4):
        for x, side in ((55, "Left"), (330, "Right")):
            c.drawString(x, 735-15*k, f"{side} paragraph in column, line {k}.")
    c.save()
    page = parse_page(src, 0, tmp_path, no_ocr)
    assert [b.get("column") for b in page["blocks"]] == [None]+[0]*4+[1]*4
    out = tmp_path/"two_column.docx"
    write_docx([page], out)
    doc = Document(out)
    assert 'w:num="2"' in doc._element.xml
    text = "\n".join(p.text for p in doc.paragraphs)
    assert text.index("line 3.") < text.index("Right paragraph")


def test_borderless_table(tmp_path):
    src = tmp_path/"borderless.pdf"
    c = Canvas(str(src))
    for i, row in enumerate([["ID", "Subject", "Score"], ["A", "Math", "94"], ["B", "Art", "87"]]):
        for j, col in enumerate(row):
            c.drawString(60+130*j, 700-24*i, col)
    c.save()
    page = parse_page(src, 0, tmp_path, no_ocr)
    assert len(page["blocks"]) == 1 and page["blocks"][0]["borderless"]
    assert page["blocks"][0]["text"].endswith("B\tArt\t87")
    out = tmp_path/"borderless.docx"
    write_docx([page], out)
    assert Document(out).tables[0].cell(1, 1).text == "Math"
    from scanstar.fidelity import _candidate
    fixed=_candidate(page,src,0)
    assert len(fixed["blocks"])==1 and fixed["blocks"][0]["type"]=="table"
    write_docx([fixed],out)
    table=Document(out).tables[0]
    assert table.columns[0].width.pt==pytest.approx(130)
    assert not table._tbl.xpath(".//w:tblBorders")
    assert table.cell(1,1).text=="Math"


def test_native_plus_scan_hidden_text_and_small_figure(tmp_path):
    src = tmp_path/"hybrid.pdf"
    c = Canvas(str(src), pagesize=(600,800))
    c.drawImage(ImageReader(Image.new("RGB", (1000,1000), "white")), 0,0,600,800)
    text = c.beginText(60,692)
    text.setTextRenderMode(3)
    text.textOut("Hidden text")
    c.drawText(text)
    c.drawString(295, 25, "3")
    c.save()

    def ocr(pic):
        sx, sy = pic.width/600, pic.height/800
        return [line("Hidden text", [60*sx,99*sy,119*sx,111*sy]),
                line("New text", [60*sx,122*sy,125*sx,135*sy])]

    p = parse_page(src, 0, tmp_path, ocr)
    assert [b["text"] for b in p["blocks"]] == ["Hidden text", "New text", "3"]
    assert p["blocks"][1]["source"] == "ocr"


def test_ocr_reading_direction_and_edits(tmp_path):
    pic = Image.new("RGB", (700, 400), "white")
    ocr = lambda im: [line("First text", [650,25,670,181], rotation=90),
                      line("Test 2", [590,25,610,136], confidence=.54, candidates=["Test Z"])]
    p = parse_image(pic, 0, tmp_path, ocr)
    assert p["layout_width"] == 400 and p["layout_height"] == 700
    assert p["blocks"][1]["bbox"] == [590,25,610,136]
    assert p["blocks"][1]["candidates"] == ["Test Z"]
    p["blocks"][1]["text"] = "Edited"
    write_docx([p], tmp_path/"photo.docx")
    assert "Edited" in "".join(t.text for t in Document(tmp_path/"photo.docx").paragraphs)


def test_ocr_scan_grid_and_ppstructure(tmp_path):
    pic = Image.new("RGB", (600,800), "white")
    drawing = ImageDraw.Draw(pic)
    for x in (60,200,340):
        drawing.line((x,300,x,400), "black", 2)
    for y in (300,350,400):
        drawing.line((60,y,340,y), "black", 2)
    ocr = lambda im: [line("A", [80,320,105,336]), line("B",[218,318,240,338]),
                      line("C",[80,366,105,384]), line("D",[220,365,245,386])]
    p = parse_image(pic, 0, tmp_path, ocr)
    assert p["blocks"][0]["text"] == "A\tB\nC\tD"

    def structure(_):
        return [dict(type="table", bbox=[50,290,380,410],
                     html="<table><tr><td colspan='2'>AB</td></tr><tr><td>C</td><td>D</td></tr></table>"),
                dict(type="formula",bbox=[100,500,400,560])]
    p = parse_image(pic, 0, tmp_path, ocr, structure)
    assert p["blocks"][0]["merges"] == [[0,0,0,1]]
    assert p["blocks"][1]["type"] == "image"
    assert Path(p["blocks"][1]["image_path"]).is_file()
    write_docx([p], tmp_path/"mixed.docx")
    assert len(Document(tmp_path/"mixed.docx").inline_shapes) == 1


def test_blank_pages_and_illustrations(tmp_path):
    src = tmp_path/"blank.pdf"
    c = Canvas(str(src))
    c.showPage()
    c.drawString(50, 750, "Illustration")
    c.drawImage(ImageReader(Image.new("RGB", (80,80), "orange")), 50, 660, 50, 50)
    c.save()
    pages = [parse_page(src, i, tmp_path, no_ocr) for i in range(2)]
    assert not pages[0]["blocks"]
    write_docx(pages, tmp_path/"illustration.docx")
    doc = Document(tmp_path/"illustration.docx")
    assert len(doc.inline_shapes) == 1 and len(doc.sections) == 2


def test_accidental_direction_on_chart_does_not_rotate_it(tmp_path):
    source = tmp_path/"chart.pdf"
    c = Canvas(str(source))
    c.drawString(50, 720, "Chart and body")
    c.drawImage(ImageReader(Image.new("RGB", (1000, 250), "navy")), 50, 150, 400, 100)
    c.save()
    ocr = lambda im: [line("A", [140, 30, 150, 50], rotation=90)]
    page = parse_page(source, 0, tmp_path, ocr)
    word = tmp_path/"chart.docx"
    write_docx([page], word)
    shape = Document(word).inline_shapes[0]
    assert shape.width / shape.height == pytest.approx(4, rel=.01)


def test_running_header_and_left_title_precede_columns(tmp_path):
    source = tmp_path/"header-columns.pdf"
    c = Canvas(str(source))
    for i in (1,2):
        c.setFont("Helvetica", 10)
        c.drawString(45, 805, f"Document index     Q{i}")
        c.setFont("Helvetica-Bold", 24)
        c.drawString(45, 742, "Summary")
        c.setFont("Helvetica", 11)
        for n in range(3):
            c.drawString(45,690-n*15,"The left column of the page")
            c.drawString(335,690-n*15,"The right column of the page")
        c.showPage()
    c.save()
    pages = [parse_page(source, i, tmp_path, no_ocr) for i in range(2)]
    assert all(p["blocks"][1]["text"] == "Summary" and "column" not in p["blocks"][1] for p in pages)
    out = tmp_path/"headers.docx"
    write_docx(pages, out)
    document = Document(out)
    assert document.sections[0].header.paragraphs[0].text == "Document index     Q1"
    assert len(document.sections[0].header.paragraphs) == 1


def test_footer_and_page_number_share_one_row(tmp_path):
    source = tmp_path/"footer.pdf"
    c = Canvas(str(source))
    c.setFont("Helvetica", 18)
    c.drawString(45, 725, "01    Annual report")
    c.setFont("Helvetica", 9)
    c.drawString(45, 40, "For course assessment")
    c.setFont("Helvetica", 10)
    c.drawString(510, 40, "01")
    c.save()
    page = parse_page(source, 0, tmp_path, no_ocr)
    out = tmp_path/"footer.docx"
    write_docx([page], out)
    doc = Document(out)
    assert doc.paragraphs[0].text == "01    Annual report"
    assert doc.sections[0].footer.paragraphs[0].text == "For course assessment\t01"


@pytest.mark.skipif(not (PROGRAM/"soffice").is_file(), reason="Requires local Writer runtime")
def test_actual_word_preview(tmp_path):
    image = Image.new("RGB", (600,800), "white")
    page = parse_image(image, 0, tmp_path, lambda _: [line("Visible in Writer", [55,105,226,121])])
    out = tmp_path / "render me.docx"
    write_docx([page], out)
    assert render_docx(out, [page]) == []
    assert out.with_suffix(".pdf").read_bytes().startswith(b"%PDF-")
    assert not list(tmp_path.glob("writer-*"))


def test_preview_reports_rendering_issues(tmp_path):
    dest = tmp_path/"quality-control.pdf"
    c = Canvas(str(dest))
    c.drawString(-5, 600, "Truncated")
    c.drawString(-5, 600, "Truncated")
    c.showPage()
    c.showPage()
    c.save()
    pages = [{"blocks": [{"type": "text", "text":"Not rendered"},
                         {"type": "image","text":""}]}] * 2
    warnings = " ".join(_check(dest, pages))
    for cause in ["空白", "图片", "重叠", "截断", "字符"]:
        assert cause in warnings
