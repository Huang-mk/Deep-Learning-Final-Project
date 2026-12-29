"""Native PDF table structure and appearance in both Word export paths."""
import json

import pdfplumber
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from scanstar import fidelity, layout, preview, word


def parse(path):
    page = layout.parse_page(path, 0, path.parent, lambda _: pytest.fail("unexpected OCR"))
    json.dumps(page)
    table, = [b for b in page["blocks"] if b["type"] == "table"]
    return page, table


def styled_report(path):
    c = Canvas(str(path), pagesize=(450, 400))
    c.drawString(35, 366, "Quarterly report")
    c.setFillColorRGB(.2, .4, .6)
    c.rect(120, 302, 230, 26, stroke=0, fill=1)
    c.setFillColorRGB(.8, .9, 1)
    c.rect(258, 215, 96, 40, stroke=0, fill=1)
    c.setStrokeColorRGB(.3, .3, .3)
    c.setLineWidth(.5)
    for y in (215, 255, 300):
        c.line(116, y, 354, y)
    for x in (116, 354):
        c.line(x, 215, x, 330)
    c.line(258, 215, 258, 300)
    c.setFillColorRGB(1, 0, 0)
    c.rect(116, 329, 238, 2, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(235, 311, "Quarter 1")
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Times-Roman", 11)
    c.drawString(123, 284, "Revenue ")
    c.setFillColorRGB(0, .4, .8)
    c.setFont("Helvetica-BoldOblique", 11)
    c.drawString(123+c.stringWidth("Revenue ", "Times-Roman", 11), 284, "net")
    c.setFont("Times-Roman", 11)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(123, 270, "excluding tax")
    c.drawRightString(348, 275, "121.54")
    c.drawString(123, 232, "Returns")
    c.save()
    return parse(path)


@pytest.mark.parametrize("positioned", [False, True])
def test_cell_colors_rules_rich_text_and_edits(tmp_path, positioned):
    src = tmp_path/"styled.pdf"
    page, table = styled_report(src)
    assert table["merges"] == [[0, 0, 0, 1]]
    assert "Revenue net excluding tax\t121.54" in table["text"]
    if positioned:
        page = fidelity._candidate(page, src, 0)
    out = tmp_path/"results.docx"
    word.write_docx([page], out)
    doc = Document(out)
    grid, = doc.tables
    assert grid.columns[0].width.pt == pytest.approx(142)
    indent = (116-doc.sections[0].left_margin.pt)*20
    assert grid._tbl.xpath("./w:tblPr/w:tblInd")[0].get(qn("w:w")) == str(round(indent))
    header = grid.cell(0, 0)
    assert header._tc is grid.cell(0, 1)._tc
    assert header._tc.xpath("./w:tcPr/w:shd")[0].get(qn("w:fill")) == "336699"
    assert str(header.paragraphs[0].runs[0].font.color.rgb) == "FFFFFF"
    top, = header._tc.xpath("./w:tcPr/w:tcBorders/w:top")
    assert top.get(qn("w:sz")) == "16" and top.get(qn("w:color")) == "FF0000"
    bottom, = header._tc.xpath("./w:tcPr/w:tcBorders/w:bottom")
    assert bottom.get(qn("w:sz")) == "4"
    assert grid.cell(2, 1)._tc.xpath("./w:tcPr/w:shd")[0].get(qn("w:fill")) == "CCE6FF"
    cell = grid.cell(1, 0)
    assert cell.text == "Revenue net\nexcluding tax"
    normal, emphasis, _ = cell.paragraphs[0].runs
    assert normal.font.name == "Times New Roman"
    assert emphasis.bold and emphasis.italic and str(emphasis.font.color.rgb) == "0066CC"
    assert grid.cell(1, 1).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT
    table["text"] = table["text"].replace("Revenue net excluding tax", "Net income")
    word.write_docx([page], out)
    assert Document(out).tables[0].cell(1, 0).text == "Net income"


@pytest.mark.parametrize("ruled", [False, True])
def test_right_aligned_numeric_columns_and_horizontal_rules(tmp_path, ruled):
    src = tmp_path/"amounts.pdf"
    c = Canvas(str(src), pagesize=(400, 400))
    if ruled:
        for y in (332, 305, 255):
            c.line(50, y, 344, y)
    for i, (a, b) in enumerate([("Product", "Amount"), ("Alpha", "2"), ("Beta", "123,000.00")]):
        c.drawString(60, 314-24*i, a)
        c.drawRightString(335, 314-24*i, b)
    c.save()
    page, table = parse(src)
    assert table["text"] == "Product\tAmount\nAlpha\t2\nBeta\t123,000.00"
    out = tmp_path/"amounts.docx"
    word.write_docx([page], out)
    grid, = Document(out).tables
    assert grid.cell(1, 1).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert not grid._tbl.xpath(".//w:tblBorders | .//w:tcBorders/w:left | .//w:tcBorders/w:right")
    if ruled:
        assert grid.cell(0, 0)._tc.xpath(".//w:tcBorders/w:top")
        assert grid.cell(0, 0)._tc.xpath(".//w:tcBorders/w:bottom")
        assert grid.cell(2, 1)._tc.xpath(".//w:tcBorders/w:bottom")
        assert not grid.cell(1, 1)._tc.xpath(".//w:tcBorders/w:bottom")
    else:
        assert not grid._tbl.xpath(".//w:tcBorders")


def test_compound_path_and_vertical_merge(tmp_path):
    src = tmp_path/"merged.pdf"
    c = Canvas(str(src), pagesize=(400, 400))
    c.setStrokeColorRGB(.2, .4, .6)
    c.setLineWidth(1.25)
    c.lines([(50, y, 330, y) for y in (330, 300, 240)] + [(180, 270, 330, 270)]
            + [(x, 240, x, 330) for x in (50, 180, 330)])
    c.drawString(57, 310, "Supplier")
    c.drawString(188, 310, "Products")
    c.drawString(57, 265, "Acme")
    c.drawString(188, 280, "A")
    c.drawString(188, 250, "B")
    c.save()
    page, table = parse(src)
    assert table["merges"] == [[1, 0, 2, 0]]
    out = tmp_path/"merged.docx"
    word.write_docx([page], out)
    grid, = Document(out).tables
    assert grid.cell(1, 0)._tc is grid.cell(2, 0)._tc
    left, = grid.cell(1, 0)._tc.xpath(".//w:tcBorders/w:left")
    assert left.get(qn("w:color")) == "336699" and left.get(qn("w:sz")) == "10"
    assert grid._tbl.xpath("./w:tr[3]/w:tc[1]/w:tcPr/w:tcBorders/w:bottom")
    assert not grid._tbl.xpath("./w:tr[2]/w:tc[1]/w:tcPr/w:tcBorders/w:bottom")


def test_tight_cjk_cell_keeps_size_after_unrelated_edit(tmp_path):
    src = tmp_path/"tight.pdf"
    c = Canvas(str(src), pagesize=(240, 240))
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    c.setFont("STSong-Light", 10.4)
    for y in (124, 156, 174):
        c.line(40, y, 137, y)
    for x in (40, 63, 137):
        c.line(x, 124, x, 174)
    c.drawCentredString(51.5, 161, "序号")
    c.drawCentredString(100, 161, "机构")
    c.drawCentredString(51.5, 136, "1")
    c.drawCentredString(100, 143, "任公司、联合资")
    c.drawCentredString(100, 130, "信评估有限公司")
    c.save()
    page, table = parse(src)
    table.update(edited=True, text=table["text"].replace("1", "2"))
    out = tmp_path/"tight.docx"
    word.write_docx([page], out)
    grid, = Document(out).tables
    assert grid.cell(0, 0).text == "序号"
    assert grid.cell(1, 0).text == "2"
    assert grid.cell(1, 1).text == "任公司、联合资\n信评估有限公司"
    assert grid._tbl.xpath("./w:tblPr/w:tblCellMar/w:left")[0].get(qn("w:w")) == "0"
    run = grid.cell(1, 1).paragraphs[0].runs[0]
    assert run.font.size.pt == 10.5
    assert int(run._r.xpath("./w:rPr/w:spacing")[0].get(qn("w:val"))) < 0


def test_diagonal_edges_in_diagram_do_not_become_columns(tmp_path):
    src = tmp_path/"diagram.pdf"
    c = Canvas(str(src), pagesize=(300, 300))
    c.rect(40, 120, 200, 100)
    c.line(40, 170, 240, 170)
    c.line(100, 220, 160, 120)
    c.line(140, 220, 200, 120)
    c.drawString(55, 145, "p = (x, y)")
    c.save()
    page = layout.parse_page(src, 0, tmp_path, lambda _: pytest.fail("unexpected OCR"))
    assert page["blocks"] and all(block["type"] != "table" for block in page["blocks"])


def test_separate_records_without_body_rules(tmp_path):
    src = tmp_path/"vertical.pdf"
    c = Canvas(str(src), pagesize=(360, 360))
    for y in (310, 285, 210):
        c.line(40, y, 320, y)
    for x in (40, 120, 248, 320):
        c.line(x, 210, x, 310)
    records = [("ID", "Method", "Value"), ("A", "Baseline", "1.0"),
               ("B", "Refinement", "2.5"), ("C", "Final", "3.0")]
    for n,row in enumerate(records):
        for x, text in zip((45, 125, 253), row):
            c.drawString(x, 293-25*n, text)
    c.save()
    page, table = parse(src)
    assert table["text"].splitlines() == ["\t".join(row) for row in records]
    out = tmp_path/"records.docx"
    word.write_docx([page],out)
    grid, = Document(out).tables
    assert grid.cell(2,1).text == "Refinement"
    assert not grid.cell(2,1)._tc.xpath(".//w:tcBorders/w:bottom")


@pytest.mark.skipif(not (preview.PROGRAM/"soffice").is_file(), reason="needs bundled Writer")
def test_render_table_geometry(tmp_path):
    page, _ = styled_report(tmp_path/"source.pdf")
    out = tmp_path/"styled.docx"
    word.write_docx([page], out)
    assert preview.render_docx(out, [page]) == []
    with pdfplumber.open(out.with_suffix(".pdf")) as pdf:
        words = {w["text"]: w for w in pdf.pages[0].extract_words()}
        assert abs(words["Revenue"]["x0"]-123) < 3
        assert abs(words["121.54"]["x1"]-348) < 3
        assert words["excluding"]["top"] > words["Revenue"]["bottom"]
