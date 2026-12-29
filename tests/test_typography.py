"""Recover headings, face changes and paragraph insets in both export paths."""
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from reportlab.pdfgen.canvas import Canvas

from scanstar import fidelity, layout, typography, word


def sample(folder):
    src = folder/"hierarchy.pdf"
    c = Canvas(str(src), pagesize=(520, 700))
    for n in (1, 2):
        if n == 1:
            c.setFont("Helvetica-Bold", 24)
            c.drawCentredString(260, 640, "Annual report")
        c.setFont("Times-Bold", 17)
        c.drawString(48, 600, f"{n}. Results")
        c.setFont("Helvetica-Bold", 14)
        c.drawString(48, 570, f"{n}.1 Regional review")
        c.setFont("Times-Roman", 12)
        c.drawString(96, 535, "These results reflect the activity recorded by each team in April and")
        c.drawString(72, 519, "the remainder of the quarter.")
        c.setFont("Courier", 12)
        c.drawString(108, 503, "source = quarterly reporting systems")
        # Synthetic bold uses text rendering mode 2 with a regular font.
        c.saveState()
        c.setLineWidth(.22)
        t = c.beginText(48, 465)
        t.setFont("Helvetica", 12)
        t.setTextRenderMode(2)
        t.textOut(f"{n}.2 Outlook")
        c.drawText(t)
        c.restoreState()
        c.setFont("Times-Italic", 12)
        c.drawRightString(445, 425, "Research team")
        c.showPage()
    c.save()
    return src, [layout.parse_page(src, i, folder, lambda _: pytest.fail("unexpected OCR")) for i in (0,1)]


@pytest.mark.parametrize("positioned", [False, True])
def test_hierarchy_and_indent_after_reopening(tmp_path, positioned):
    src, pages = sample(tmp_path)
    if positioned:
        pages = [fidelity._candidate(page, src, i) for i, page in enumerate(pages)]
    target = tmp_path/"levels.docx"
    word.write_docx(pages, target)
    doc = Document(target)
    titles = [(p.text,p.style.name) for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert titles == [("Annual report", "Heading 1"), ("1. Results", "Heading 2"),
                      ("1.1 Regional review", "Heading 3"), ("1.2 Outlook", "Heading 4"),
                      ("2. Results", "Heading 2"), ("2.1 Regional review", "Heading 3"),
                      ("2.2 Outlook", "Heading 4")]
    assert next(p for p in doc.paragraphs if p.text == "1.2 Outlook").runs[0].bold
    p = next(p for p in doc.paragraphs if p.text.startswith("These"))
    assert "remainder" in p.text and "source" not in p.text
    assert p.runs[0].font.name == "Times New Roman"
    assert p.paragraph_format.first_line_indent.pt == pytest.approx(24)
    code = next(p for p in doc.paragraphs if p.text.startswith("source"))
    assert code.runs[0].font.name == "Courier New"
    if not positioned:
        section = doc.sections[0]
        assert p.paragraph_format.left_indent.pt + section.left_margin.pt == pytest.approx(72)
        assert p.paragraph_format.right_indent.pt > 15
        assert code.paragraph_format.left_indent.pt + section.left_margin.pt == pytest.approx(108)
        sign = next(p for p in doc.paragraphs if p.text == "Research team")
        assert sign.alignment == WD_ALIGN_PARAGRAPH.RIGHT
        assert sign.paragraph_format.right_indent.pt + section.right_margin.pt == pytest.approx(75)
        assert doc.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER


def test_family_names_and_cjk_font_changes():
    def face(name):
        p = Document().add_paragraph()
        word._font(p.add_run("文字"), layout._font(dict(fontname=name, size=10.5)), 10.5)
        return p.runs[0]
    for name, expected in (("ABCDEF+SimSun-0", "宋体"), ("MicrosoftYaHei-Bold-0", "微软雅黑"),
                           ("FangSong_GB2312", "仿宋"), ("KaiTi", "楷体"),
                           ("STZhongsong", "华文中宋"), ("NotoSansCJKsc-Regular", "Noto Sans CJK SC")):
        assert face(name)._r.xpath(".//w:rFonts/@w:eastAsia") == [expected]
    roman = face("ZYXWVU+TimesNewRomanPS-BoldItalicMT")
    assert roman.font.name == "Times New Roman" and roman.bold and roman.italic
    assert face("Georgia-Italic").font.name == "Georgia"
    assert face("Consolas").font.name == "Consolas"
    assert face("Verdana-Bold").font.name == "Verdana"
    assert face("ArialNarrow-BoldMT").font.name == "Arial Narrow"
    assert typography.is_heading(dict(text="一、授信情况", style=dict(size=12,bold=True)),12)
    assert not typography.is_heading(dict(text="一、列举普通项目。", style=dict(size=12,bold=False)),12)


def test_font_boundary_overrides_line_pair_model(monkeypatch):
    monkeypatch.setattr(word, "probability", lambda *args: .999)
    a = dict(type="text", source="pdf", text="ordinary text", bbox=[20,20,380,32],
             style=dict(size=12, font="SimSun"))
    b = dict(a, text="new paragraph", bbox=[20,36,385,48], style=dict(size=12, font="KaiTi"))
    assert not word._continue(a,b,400)
    assert word._continue(a,dict(b, style=a["style"]),400)


def test_baseline_changes_inside_prose(tmp_path):
    src = tmp_path/"inline.pdf"
    c = Canvas(str(src))
    x = 55
    for text, size, rise in (("The energy E = mc", 12, 0), ("2", 8, 5),
                             (" or index x", 12, 0), ("1", 8, -3), (" appears here.", 12, 0)):
        c.setFont("Times-Roman", size)
        c.drawString(x, 680+rise, text)
        x += c.stringWidth(text, "Times-Roman", size)
    c.save()
    page = layout.parse_page(src, 0, tmp_path, None)
    for model in (page, fidelity._candidate(page, src, 0)):
        target = tmp_path/"inline.docx"
        word.write_docx([model],target)
        doc = Document(target)
        para, = (p for p in doc.paragraphs if p.text)
        assert para.text == "The energy E = mc2 or index x1 appears here."
        assert para._p.xpath(".//w:position/@w:val") == ["10", "-6"]


def test_implicit_pdf_space_is_not_counted_as_letter_spacing(tmp_path):
    src = tmp_path/"separate-words.pdf"
    c = Canvas(str(src))
    c.setFont("Times-Bold", 12)
    c.drawString(50, 700, "Separate")
    c.drawString(53+c.stringWidth("Separate","Times-Bold",12),700,"words")
    c.save()
    lines, _ = layout.native_positioned(src,0)
    assert lines[0]["text"] == "Separate words"
    assert abs(lines[0]["runs"][0]["extra"]) < .01


def test_typeset_sections_share_size_but_not_level():
    main = dict(source="pdf",type="heading", text="II. METHOD",style=dict(size=10))
    small_caps = dict(main, text="I. INTRODUCTION", style=dict(size=8),
                      runs=[dict(text="I. I", style=dict(size=10)),dict(text="NTRODUCTION", style=dict(size=8))])
    sub = dict(main,text="A. Error analysis",style=dict(size=10,italic=True))
    assert all(typography.is_heading(b,10) for b in (main,sub,small_caps))
    typography.rank_headings([main,sub,small_caps])
    assert (main["level"],sub["level"],small_caps["level"]) == (1,2,1)
