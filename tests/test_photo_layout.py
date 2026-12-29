from PIL import Image
from scanstar import layout,engine,vision


def test_figure_cannot_hide_body_text(tmp_path):
    pic=Image.new("RGB",(780,940),"white")
    def read(img):
        return [dict(text=f"Source paragraph line {i} for reviewing documents.",
                     bbox=[70,110+i*55,590,146+i*55],confidence=.98) for i in range(10)]
    def structure(img):
        return [dict(type="image",bbox=[20,30,750,740]),dict(type="figure",bbox=[80,810,395,925])]
    page=layout.parse_image(pic,0,tmp_path,read,structure)
    assert [a["text"] for a in page["blocks"] if a["type"]!="image"]==[r["text"] for r in read(pic)]
    assert sum(b["type"]=="image" for b in page["blocks"])==1
    assert any("可编辑" in warning for warning in page["warnings"])


def test_rotation_keeps_source_click_and_upright_word_positions(tmp_path,monkeypatch):
    path=tmp_path/"sample.png"
    Image.new("RGB",(350,250),"white").save(path)
    def worker(mode,img):
        assert mode=="ocr" and img.shape[:2]==(350,250)
        return [dict(text="Upper line",confidence=.97,bbox=[10,35,150,62]),
                dict(text="Lower line",confidence=.98,bbox=[10,100,150,127])]
    monkeypatch.setattr(vision.paddle,"call",worker)
    page=engine.parse(path,0,tmp_path,rotation=270,enhance=False)
    assert (page["layout_width"],page["layout_height"])==(250,350)
    assert (page["width"],page["height"])==(350,250)
    a,b=page["blocks"]
    assert a["layout_bbox"]==[10,35,150,62] and a["bbox"]==[288,10,315,150]
    assert b["layout_bbox"]==[10,100,150,127] and b["bbox"]==[223,10,250,150]


def test_partial_and_malformed_tables_keep_ocr_lines(tmp_path):
    pic = Image.new("RGB", (800, 1000), "white")
    lines = [dict(text=f"原始文字第{i}行", bbox=[100, 75+i*60, 420, 105+i*60],
                  confidence=.8, candidates=["候选"]) for i in range(9)]
    for markup in (None, "<table><tr><td>" + "）T中" * 40 + "</td></tr></table>", "<table><tr><td rowspan='3'>错位</td></tr></table>",
                   "<table><tr><td>少量文字</td></tr></table>"):
        region = dict(type="table", bbox=[50, 40, 600, 650], html=markup)
        page = layout.parse_image(pic, 0, tmp_path, lambda _: lines, lambda _: [region])
        assert [b["text"] for b in page["blocks"]] == [l["text"] for l in lines]
        assert all(b["candidates"] == ["候选"] for b in page["blocks"])
        assert any("文字行" in msg for msg in page["warnings"])


def test_curved_form_uses_every_line_once(tmp_path):
    from PIL import ImageDraw
    pic = Image.new("RGB", (900, 1200), "white")
    draw = ImageDraw.Draw(pic)
    for x in (70, 320, 540, 830):
        draw.line([(x, 80), (x+9, 640), (x-5, 1110)], fill="black", width=3)
    for y in (86, 430, 770, 1100):
        draw.line([(60,y), (430,y+7), (840,y-3)], fill="black", width=3)
    lines = [dict(text=f"条目{i}{j}", bbox=[112+240*j, 130+350*i, 219+240*j, 160+350*i],
                  confidence=.99) for i in range(3) for j in range(2)]
    lines.append(dict(text="续行", bbox=[111, 184, 222, 213], confidence=.73))

    def unexpected(_):
        raise AssertionError("A complete form should not trigger another full OCR pass")

    page = layout.parse_image(pic, 0, tmp_path, lambda _: lines, unexpected)
    table, = page["blocks"]
    assert table["type"] == "table"
    assert table["text"] == "条目00 续行\t条目01\t\n条目10\t条目11\t\n条目20\t条目21\t"
    assert any("续行" in msg for msg in page["warnings"])
    outside = dict(text="页外说明", bbox=[100, 1130, 300, 1160], confidence=.97)
    assert layout._photo_grid(pic, lines + [outside]) is None


def test_overlapping_figures_do_not_hide_entire_scan(tmp_path):
    pic = Image.new("RGB", (650, 800), "white")
    lines = [dict(text=f"短行{i}", bbox=[60, 70+i*80, 250, 90+i*80],
                  confidence=.94) for i in range(8)]
    regions = [dict(type="figure",bbox=[20,10,450,365]),
               dict(type="chart",bbox=[20,345,450,730])]
    page = layout.parse_image(pic, 0, tmp_path, lambda _: lines, lambda _: regions)
    assert [b["text"] for b in page["blocks"]] == [l["text"] for l in lines]
