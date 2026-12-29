"""Round trips for page-anchored text and editable tables on the same page."""
from copy import deepcopy

import numpy as np
import pdfplumber
import pytest
from docx import Document
from PIL import Image,ImageDraw
from reportlab.pdfgen.canvas import Canvas

from scanstar import fidelity, layout, preview, word


def report(folder):
    pdf=folder/'report.pdf'
    c=Canvas(str(pdf),pagesize=(500,650))
    c.setFillColorRGB(.1,.25,.55)
    c.rect(0,555,500,95,fill=1,stroke=0)
    c.setFillColorRGB(1,1,1)
    c.setFont("Helvetica-Bold",18)
    c.drawString(45,590,"Project Alpha")
    c.setFillColorRGB(0,0,0)
    c.setFont("Helvetica",11)
    c.drawString(45,500,"Reference 12345")
    c.drawString(45,472,"Reference 12345")
    for x in (45,220,455):
        c.line(x,290,x,380)
    for y in (290,320,350,380):
        c.line(45,y,455,y)
    for i,(a,b) in enumerate([("Region","Amount"),("West","245.00"),("East","125.00")]):
        c.drawString(52,360-i*30,a)
        c.drawString(230,360-i*30,b)
    c.drawString(45,181,"Bottom paragraph stays in place.")
    c.save()
    return pdf,layout.parse_page(pdf,0,folder,lambda _:pytest.fail("expected native text"))


def test_corrected_frames_and_grid(tmp_path):
    src,page=report(tmp_path)
    refs=[b for b in page["blocks"] if b["text"]=="Reference 12345"]
    grid=next(b for b in page["blocks"] if b["type"]=="table")
    refs[1].update(edited=True,source_text=refs[1]["text"],text="Reference 54321")
    grid.update(edited=True,source_text=grid["text"],text=grid["text"].replace("245.00","240.00"))
    fixed=fidelity._candidate(page,src,0)
    assert fixed and fixed["positioned"]
    path=tmp_path/'check.docx'
    word.write_docx([fixed],path)
    document=Document(path)
    texts=[p.text for p in document.paragraphs if p.text]
    assert texts==["Project Alpha","Reference 12345","Reference 54321","Bottom paragraph stays in place."]
    assert document.tables[0].cell(1,1).text=="240.00"
    assert len(document._element.xpath('.//w:framePr'))==4
    assert not document._element.xpath('.//w:vanish')
    assert len(document._element.xpath('.//w:tbl'))==1
    # Each anchor is independently editable, not a full-page screenshot.
    banner,=[b for b in fixed["blocks"] if b["type"]=="image"]
    assert banner["bbox"][3]<105
    assert not refs[0].get("edited")
    refs[1]["text"]="Multiple\nparagraphs"
    assert fidelity._candidate(page,src,0) is None
    refs[1]["text"]="A correction that would overflow this short field by several lines."*2
    assert fidelity._candidate(page,src,0) is None


def test_ambiguous_and_deleted_edits(tmp_path):
    src,page=report(tmp_path)
    fixed=fidelity._candidate(page,src,0)
    line=next(b for b in fixed["blocks"] if b["text"]=="Project Alpha")
    edit=dict(line,edited=True,source_text=line["text"],text="")
    assert not fidelity._apply_edits([edit],[line,deepcopy(line)],[])
    assert fidelity._apply_edits([edit],[line],[])
    assert not line["text"]
    assert not fidelity._apply_edits([dict(edit,source="ocr")],[line],[])


def test_pixel_equality_is_strict(monkeypatch):
    class Small:
        def __init__(self):
            self.pixels=np.full((15,15,3),255,dtype=np.uint8)

        def get_size(self):
            return (10,10)

    monkeypatch.setattr(fidelity,"_pixels",lambda pg:pg.pixels)
    a,b=Small(),Small()
    assert fidelity._measure(a,b)==(1,True,0)
    b.pixels[6,9,0]=254
    edge,equal,loss=fidelity._measure(a,b)
    assert edge==1 and not equal and loss>0


def test_chart_labels_and_uncertain_logos():
    im=Image.new("RGB",(300,180),"white")
    draw=ImageDraw.Draw(im)
    draw.text((40,20),"Monthly sales",fill="black",font_size=20)
    draw.text((40,70),"Monthly sales",fill="black",font_size=20)
    draw.line((20,74,210,74),fill="black")
    draw.text((40,120),"Monthly sales",fill="black",font_size=20)
    labels=[dict(text="Monthly sales",bbox=[38,y,174,y+28],confidence=confidence)
            for y,confidence in [(20,.98),(70,.98),(120,.47)]]
    fidelity._lift_labels(im,300,180,labels)
    assert labels[0]["lifted"] and labels[0]["runs"][0]["text"]=="Monthly sales"
    assert im.crop((38,20,174,48)).convert("L").getextrema()==(255,255)
    for label in labels[1:]:
        assert not label.get("lifted")
        assert im.crop(tuple(label["bbox"])).convert("L").getextrema()[0]<100


@pytest.mark.skipif(not any((d/"soffice").is_file() for d in (preview.PROGRAM,preview.SYSTEM_PROGRAM)),
                    reason="Requires local Writer")
def test_local_render_and_single_line_correction(tmp_path):
    src,page=report(tmp_path)
    coords=[]
    for revision in (0,1):
        if revision:
            ref=next(b for b in page['blocks'] if b["text"]=="Reference 12345")
            ref.update(edited=True,source_text=ref["text"],text="Reference 54321")
        file=tmp_path/f"rev{revision}.docx"
        word.write_docx([page],file)
        checks=[]
        assert fidelity.render(file,[page],src,checks)==[]
        check,=checks
        assert check["positioned"] and check["tables"]==1 and check["graphics"]
        assert not check["pixels_equal"] and check["editable_chars"]>50
        assert len(Document(file).tables)==1
        with pdfplumber.open(file.with_suffix(".pdf")) as pdf:
            p,=pdf.pages
            bottom,=[w for w in p.extract_words() if w["text"]=="Bottom"]
            coords.append((bottom["x0"],bottom["top"]))
            assert abs(bottom["x0"]-45)<2 and abs(bottom["bottom"]-469)<5
            assert ("54321" in p.extract_text())==bool(revision)
    assert coords[0]==coords[1]
