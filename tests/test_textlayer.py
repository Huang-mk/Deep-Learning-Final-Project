"""The hidden-text shortcut must fall back on the slightest discrepancy."""
from types import SimpleNamespace

import pytest
from PIL import ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from scanstar import layout, vision


SENTENCE = "An editable line of text for the verification test."


def fixture(tmp_path, issue):
    size = (360, 320)
    original = tmp_path/"original.pdf"
    page = Canvas(str(original), pagesize=size)
    page.setFont("Helvetica", 12)
    for n in range(8):
        page.drawString(30, 290-30*n, SENTENCE)
    page.save()
    image = layout._render(original, 0)
    draw = ImageDraw.Draw(image)
    if issue == "figure":
        draw.rectangle((350, 900, 380, 930), fill="#ffddaa")
    if issue == "ruling":
        draw.line((100, 240, 1100, 240), fill="black", width=2)
    target = tmp_path/"layer.pdf"
    pdf = Canvas(str(target), pagesize=size)
    pdf.drawImage(ImageReader(image), 0, 0, width=size[0], height=size[1])
    for i in range(8):
        if issue == "missing" and i == 2:
            continue
        text = pdf.beginText(30, 290-30*i)
        if issue != "visible":
            text.setTextRenderMode(3)
        text.setFont("Helvetica",12)
        text.textOut(SENTENCE)
        pdf.drawText(text)
    pdf.save()
    return target


@pytest.mark.parametrize("issue", ["clean", "visible", "missing", "figure", "ruling",
                                    "mismatch", "low-score", "offline"])
def test_invisible_layer_gate(issue, tmp_path, monkeypatch):
    target = fixture(tmp_path, issue)
    samples, full = [], []

    def recognizer(crop, **options):
        samples.append(crop.shape)
        if issue == "offline":
            raise RuntimeError("not available")
        return SimpleNamespace(txts=["other" if issue == "mismatch" else SENTENCE],
                               scores=[.75 if issue == "low-score" else .995])

    def full_page(image):
        full.append(image.size)
        return []

    monkeypatch.setattr(vision, "lite", lambda: recognizer)
    page = layout.parse_page(target, 0, tmp_path, full_page)
    if issue == "clean":
        assert not full and len(samples) == 3
        assert all(h < 100 for h,w,c in samples)
        assert [b["text"] for b in page["blocks"]] == [SENTENCE]*8
    else:
        assert len(full) == 1
        if issue in {"visible", "missing", "figure", "ruling"}:
            assert not samples

