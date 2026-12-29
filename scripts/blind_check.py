"""Fixed supplemental audit. Generate all references before the first conversion."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unicodedata

from docx import Document
from docx.table import Table
from PIL import Image, ImageDraw, ImageFont
import pypdfium2 as pdfium
from rapidfuzz.distance import Levenshtein
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
from reportlab.lib.colors import HexColor

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scanstar.app import Job
from scanstar.vision import paddle
from scripts.eval_ocr import Memory

OUT=ROOT/"reports/blind"
FONTS=Path("/mnt/c/Windows/Fonts")
TABLE=[
    ["物品名称","应归还数量","实际归还数量"],
    ["放大镜","18","17"],
    ["温度计","12","12"],
    ["塑料滴管","30","29"],
    ["便携秤","6","6"],
]
TITLE="自然观察课器材归还单"
INTRO="周四下午，值班员对南楼实验室的借用器材进行了清点。"
NOTE="两件尚未归还的器材由带队教师负责核实，下周一再次清点。"
HEAD="老街修缮随笔"
LEFT=[
    "桥头的石阶",
    "清晨，工人把松动的条石逐块抬起，",
    "在背面标好位置。石面有深浅不同的",
    "车辙，几处边角已被脚步磨圆。",
    "工匠将碎石填入空隙，压实后再把条",
    "石安回原位。铺完最后一块时，街口",
    "的早点铺刚刚收摊。",
]
RIGHT=[
    "巷尾的木窗",
    "午后，木匠从旧窗框上卸下铜扣。",
    "窗棂的榫头尚好，只需替换两根被",
    "雨水浸坏的横木。",
    "木窗装好后，店主轻轻一推，阳光",
    "落在柜台上。他把修缮日期写进账",
    "册，又把旧铜扣装了回去。",
]
SCAN=[
    "潮间带野外记录",
    "Field notes from the northern shore",
    "观察时间为清晨六点，退潮后岩面仍然湿润。",
    "队员沿岸步行约两百米，在三处浅水洼记录了小鱼的活动。",
    "Sample B17 was collected near a shaded rock.",
    "Water temperature was 18.6 degrees Celsius.",
    "返程前，小组再次检查了样品标签和记录本。",
    "下一次观察将安排在同一地点的涨潮时段。",
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(text):
    return "".join(unicodedata.normalize("NFKC",text).split())


def sources():
    pdfmetrics.registerFont(TTFont("Song",str(FONTS/"simsun.ttc")))
    pdfmetrics.registerFont(TTFont("Black",str(FONTS/"simhei.ttf")))
    records=[]
    for kind in ("inventory","street","shore"):
        src=OUT/(kind+".pdf")
        page=Canvas(str(src),pagesize=(612,792),invariant=1)
        def line(x,y,text,pt=13,face="Song"):
            assert x+pdfmetrics.stringWidth(text,face,pt)<=598
            page.setFillColor(HexColor("#163350"))
            page.setFont(face,pt)
            page.drawString(x,792-y,text)
        if kind=="inventory":
            rows=[TITLE,INTRO,*["\t".join(row) for row in TABLE],NOTE]
            line(55,92,TITLE,23,"Black")
            line(55,146,INTRO)
            page.setStrokeColor(HexColor("#425668"))
            for i in range(6):
                page.line(55,585-i*48,556,585-i*48)
            for x in [55,222,389,556]:
                page.line(x,585,x,345)
            for i,row in enumerate(TABLE):
                for j,cell in enumerate(row):
                    line(70+167*j,237+i*48,cell,14,"Black" if i==0 else "Song")
            line(55,514,NOTE)
        elif kind=="street":
            rows=[HEAD,*LEFT,*RIGHT]
            line(50,105,HEAD,25,"Black")
            for x,part in [(50,LEFT),(327,RIGHT)]:
                for i,s in enumerate(part):
                    line(x,180+i*29,s,17 if i==0 else 12,"Black" if i==0 else "Song")
        else:
            rows=SCAN
            canvas=Image.new("L",(1836,2376),255)
            draw=ImageDraw.Draw(canvas)
            for i,s in enumerate(rows):
                font=ImageFont.truetype(str(FONTS/"msyh.ttc"),76 if not i else 42)
                assert draw.textlength(s,font=font)<1490
                draw.text((165,220+175*i),s,font=font,fill=24)
            page.drawImage(ImageReader(canvas),0,0,width=612,height=792)
        page.save()
        with pdfium.PdfDocument(src) as doc:
            assert len(doc)==1
            text_page=doc[0].get_textpage()
            count=text_page.count_chars()
            assert (count==0)==(kind=="shore")
        records.append(dict(name=kind,source_hash=digest(src),expected_text="\n".join(rows),
                            tables=[TABLE] if kind=="inventory" else [],native_chars=count))
    (OUT/"expected.json").write_text(json.dumps(records,ensure_ascii=False,indent=2)+"\n")
    return records


def evaluate(item):
    name=item["name"]
    src=OUT/(name+".pdf")
    job=Job("blind-"+name,"audit","pdf-to-word",src.name,src,"balanced",False)
    start=time.perf_counter()
    job.run("process",{})
    elapsed=time.perf_counter()-start
    if job.status!="done":
        raise RuntimeError(job.error)
    path=OUT/(name+".docx")
    job.target.replace(path)
    preview=job.target.with_suffix(".pdf")
    count=0
    if preview.is_file():
        retained=OUT/(name+"-preview.pdf")
        preview.replace(retained)
        with pdfium.PdfDocument(retained) as doc:
            count=len(doc)
    doc=Document(path)
    text=[p.text for p in doc.sections[0].header.paragraphs]
    tables=[]
    for node in doc.iter_inner_content():
        if isinstance(node, Table):
            grid=[[c.text for c in row.cells] for row in node.rows]
            text.extend("\t".join(row) for row in grid)
            tables.append(grid)
        else:
            text.append(node.text)
    text.extend(p.text for p in doc.sections[-1].footer.paragraphs)
    actual="\n".join(text)
    ref,hyp=map(normalize,(item["expected_text"],actual))
    errors=Levenshtein.distance(ref,hyp)
    cell_total=correct=0
    for t,table in enumerate(item["tables"]):
        for i,row in enumerate(table):
            for j,val in enumerate(row):
                cell_total+=1
                if t<len(tables) and i<len(tables[t]) and j<len(tables[t][i]):
                    correct+=normalize(val)==normalize(tables[t][i][j])
    edit_ok=False
    if tables:
        with TemporaryDirectory(dir=OUT) as folder:
            copy=Path(folder)/"edit.docx"
            doc.tables[0].cell(1,2).text="复核完成"
            doc.tables[0].add_row().cells[0].text="补充行"
            doc.save(copy)
            new=Document(copy).tables[0]
            edit_ok=(new.cell(1,2).text=="复核完成" and new.rows[-1].cells[0].text=="补充行")
    return dict(name=name,source_hash=digest(src),word_hash=digest(path),elapsed_s=round(elapsed,3),
                preview_pages=count,text=actual,tables=tables,correct=correct,total=cell_total,
                can_edit_table=edit_ok if cell_total else None,chars=len(ref),predicted=len(hyp),
                errors=errors,cer=errors/len(ref),warnings=job.warnings+job.pages[0]["warnings"],
                image_processing=job.pages[0]["processing"])


def main():
    global OUT
    if (OUT/"results.json").exists():
        OUT=OUT/("run-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    OUT.mkdir(parents=True,exist_ok=True)
    cases=sources()
    payload={"started":datetime.now(timezone.utc).isoformat(),
             "version":{p.name:digest(p) for p in (ROOT/"scanstar").glob("*.py")},
             "cases":[]}
    for case in cases:
        with Memory() as memory:
            checked=evaluate(case)
        checked["peak_mib"]=round(memory.peak/2**20,1)
        print(checked,flush=True)
        payload["cases"].append(checked)
        (OUT/"results.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    try:
        main()
    finally:
        paddle.stop()
