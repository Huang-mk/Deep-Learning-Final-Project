"""Generate ground-truthed bilingual documents. All phone artifacts are simulated."""
from __future__ import annotations

import io
import json
import os
import random
from pathlib import Path

import cv2
import numpy as np
import pikepdf
import pypdfium2 as pdfium
from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "fixtures" / "generated"
FONTS = Path(os.environ.get("SCANSTAR_FONTS", "C:/Windows/Fonts" if os.name == "nt" else "/mnt/c/Windows/Fonts"))
W, H = 595, 842
GROUPS = {"native":(10,4), "scan":(8,3), "mixed":(6,4), "photo":(10,1), "table":(8,4),
          "column":(6,4), "hidden":(4,3), "compressed":(6,3), "stress":(1,30),
          "blank":(2,1), "damaged":(2,0), "encrypted":(2,1)}

TOPICS = (
    ("城市交通流量调查", "Traffic Survey", "客运量", "passengers"),
    ("工程材料采购合同", "Supply Agreement", "采购量", "items"),
    ("计算机网络实验记录", "Network Lab", "数据量", "packets"),
    ("校园节水调研报告", "Water Use", "用水量", "litres"),
    ("智慧图书馆管理方案", "Library Service", "借阅量", "loans"),
    ("校园无线网络改造项目", "Wireless Network", "连接数", "connections"),
    ("区域能源需求预测", "Energy Forecast", "发电量", "kilowatts"),
    ("教学资源质量评估", "Teaching Resources", "访问量", "visits"),
    ("仓储配送服务协议", "Delivery Service", "订单量", "orders"),
    ("机器视觉课程讲义", "Machine Vision", "图像数", "images"),
)


def pdf_buffer(size=(W,H)):
    raw = io.BytesIO()
    return Canvas(raw, pagesize=size, invariant=True, pageCompression=1), raw


def raster(lines, scale=2.5, top=0, bottom=H):
    drawing, buf = pdf_buffer((W, bottom-top))
    draw_lines(drawing, lines, bottom=bottom)
    drawing.save()
    with pdfium.PdfDocument(buf.getvalue()) as doc:
        page = doc[0]
        bitmap = page.render(scale=scale)
        img = bitmap.to_pil().convert("RGB").copy()
        bitmap.close()
        page.close()
    return img


def draw_lines(c, lines, bottom=H, invisible=False):
    c.saveState()
    for x,y,s,f,pt,color in lines:
        t = c.beginText(x,bottom-y)
        t.setFont(f,pt)
        t.setFillColor(HexColor(color))
        if invisible:
            t.setTextRenderMode(3)
        t.textOut(s)
        c.drawText(t)
    c.restoreState()


def put_image(c, im, x=0, y=0, width=W, height=H, jpeg=None):
    if jpeg:
        b = io.BytesIO()
        im.save(b, "JPEG", quality=jpeg)
        b.seek(0)
        data = ImageReader(b)
    else:
        data = ImageReader(im)
    c.drawImage(data,x,y,width,height)


def text_lines(index, page, test, kind, rng):
    topic, eng, term, unit = TOPICS[index % len(TOPICS)]
    english = index in (2, 7)
    family = "Song" if test else "Yahei"
    left = 49 if test else 57
    accent = "#0F6255" if test else "#1F4771"
    body = "#172031"
    serial = f"{index+1:02d}-{page+1:02d}"
    title = eng if english else topic
    main, center, tail = [], [], []
    main.append((left,52,("Study notes" if english else "资料汇编") + "    " + serial, family,10,accent))
    x = (W-pdfmetrics.stringWidth(title,"Heavy",21))/2 if test else left
    main.append((x,105,title,"Heavy",21,body))
    tail.append((W/2-7,800,str(page+1),family,10,body))
    if kind == "table":
        main.append((left,151, "Records" if english else "数据核对记录","Heavy",14,accent))
        tail.insert(0,(left,568,"Verified by both teams." if english else "注：双方确认记录后，各保留一份原件。",family,11,body))
        return main,[],tail
    cols = 2 if kind == "column" else 1
    width = (W-2*left-28*(cols-1))/cols
    pt = (10.5 if cols == 2 else 12) + (0.5 if test else 0)
    for section in range(cols):
        xx = left + section*(width+28)
        y = 162
        for paragraph in range(4 if cols == 1 else 3):
            value = rng.randint(122, 931)
            ratio = rng.randint(10,78)
            month = (page+paragraph+section)%12+1
            if english:
                label = ("Scope","Observations","Review","Next steps")[paragraph]
                words = (f"In month {month}, we counted {value} {unit} in the sample. "
                         f"This is a change of {ratio}% compared with the previous period. "
                         "The review group collected data at the same time each day. "
                         "A second reading is required for unusual values.")
            else:
                label = ("项目背景","抽样记录","结果分析","后续安排")[paragraph]
                words = (f"第{month}月记录显示，本期{term}为{value}，较上期增长{ratio}%。"
                         "记录员每天在相同时间段采集数据，并使用独立样本复核。"
                         "若记录存在偏差，应查明原因，保留原始数据和修订说明。")
                if index in (1,4,6,9) and paragraph == 1:
                    words += f"  Report {serial}   Group {section+1}"
            center.append((xx,y,f"{paragraph+1}. {label}","Heavy",pt+1,accent))
            y += 27
            line = ""
            for token in (words.split(" ") if english else words):
                new = line + (" " if english and line else "") + token
                if pdfmetrics.stringWidth(new,family,pt) > width:
                    center.append((xx,y,line,family,pt,body))
                    y += 21
                    line = token
                else:
                    line = new
            center.append((xx,y,line,family,pt,body))
            y += 47 if cols == 1 else 39
        if y > 800:
            raise ValueError((kind,index,page,y))
    return main,center,tail


def draw_table(c, index, page, test, rng):
    style = ("ruled","ruled","borderless","merged")[page % 4]
    english = index in (2,7)
    cells = [["Month","Team A","Team B","Total"] if english else ["月份","第一组","第二组","合计"]]
    if style == "merged":
        cells.insert(0, ["Monthly results" if english else "月度数据汇总", "", "", ""])
    for month in range(1,9):
        a,b = rng.randint(45,500), rng.randint(25,550)
        cells.append([str(month) + ("" if english else "月"),str(a),str(b),str(a+b)])
    x0 = 49 if test else 57
    step = (W-2*x0)/4
    start,dy = H-184,34
    c.setFillColor(HexColor("#E3EDF9" if not test else "#E2F2E9"))
    c.rect(x0,start-dy,4*step,dy,fill=1,stroke=0)
    c.setStrokeColor(HexColor("#5F7588"))
    c.setLineWidth(.6)
    if style != "borderless":
        for i in range(len(cells)+1):
            c.line(x0,start-dy*i,x0+4*step,start-dy*i)
        for j in range(5):
            skip = style=="merged" and 0<j<4
            c.line(x0+j*step,start-dy*skip,x0+j*step,start-dy*len(cells))
    for i,row in enumerate(cells):
        for j,val in enumerate(row):
            x = x0 + j*step + 15
            draw_lines(c,[(x,184+dy*i+22,val,"Heavy" if i==0 else "Yahei",12,"#172031")])
    return {"cells":cells, "table_style":style}


def phone(im,seed):
    a = np.asarray(im)
    h,w = a.shape[:2]
    r = np.random.default_rng(seed)
    points = np.float32([[0,0],[w,0],[w,h],[0,h]])
    target = np.float32([[w*.04,h*.03],[w*.95,h*.04],[w*.97,h*.95],[w*.06,h*.98]])
    target += r.uniform(-.02,.02,(4,2)).astype("float32") * np.float32([w,h])
    out = cv2.warpPerspective(a,cv2.getPerspectiveTransform(points,target),(w,h),borderValue=(104,97,87))
    shadow = cv2.resize(r.uniform(.53,1.04,(3,2)).astype("float32"),(w,h))
    out = out.astype("float32") * shadow[:,:,None] + r.standard_normal((h,w,1),dtype="float32")*4
    out = cv2.GaussianBlur(out,(5,5),.50+.14*(seed%5))
    return Image.fromarray(np.clip(out,0,255).astype("uint8"))


def one_page(c, kind, index, page, test, target):
    seed = 84000 + index*400 + page + list(GROUPS).index(kind)*7000
    rng = random.Random(seed)
    gt = {"text":"", "cells":[]}
    if kind == "blank":
        return gt
    if kind == "stress":
        kind = ("native","mixed","table","native","column","scan")[page%6]
    first,mid,last = text_lines(index,page,test,kind,rng)
    all_lines = first + mid + last
    truth = [ln[2] for ln in first+mid]
    if kind == "table":
        draw_lines(c,all_lines)
        gt.update(draw_table(c,index,page,test,rng))
        truth.extend("\t".join(row) for row in gt["cells"])
    elif kind == "mixed":
        if page%2 == 0:
            draw_lines(c,first+last)
            im = raster(mid, 2.1, top=120, bottom=752)
            put_image(c,im,0,H-752,W,632)
        else:
            # A selectable footer must not hide a full scan in page classification.
            put_image(c,raster(first+mid,2.0,bottom=765),0,H-765,W,765)
            draw_lines(c,last)
    elif kind in ("scan","photo","hidden","compressed"):
        im = raster(all_lines, 2.8 if kind=="scan" else 2.1)
        turns = 0
        if kind == "photo":
            im = phone(im,seed)
            turns = (0,0,1,2,3)[index%5]
            im.rotate(-90*turns,expand=True).save(target,"JPEG",quality=88)
            gt.update(simulated=True, clockwise=90*turns)
        else:
            if kind == "scan" and page%3 == 2:
                turns = 1 + index%3
                im = im.rotate(-90*turns,expand=True)
            size = (H,W) if turns%2 else (W,H)
            c.setPageSize(size)
            if kind=="scan" and page%3 == 1:
                im = im.convert("L")
            put_image(c,im,width=size[0],height=size[1],jpeg=52 if kind=="compressed" else None)
            if kind == "hidden":
                draw_lines(c,all_lines,invisible=True)
            gt["clockwise"] = 90*turns
    else:
        draw_lines(c,all_lines)
        if kind == "native" and page%2:
            # Include an unlabeled figure, preserving the ground-truth reading order.
            chart = np.full((165,720,3),247,dtype="uint8")
            for n in range(12):
                cv2.rectangle(chart,(20+n*58,156),(56+n*58,rng.randrange(8,117)),(35,88,159),-1)
            put_image(c, Image.fromarray(chart), 53, 82, 324, 74)
    gt["text"] = "\n".join(truth + [ln[2] for ln in last])
    return gt


def generate():
    cv2.setNumThreads(1)
    for alias,name in (("Yahei","msyh.ttc"),("Heavy","msyhbd.ttc"),("Song","simsun.ttc")):
        pdfmetrics.registerFont(TTFont(alias,str(FONTS/name),subfontIndex=0))
    OUT.mkdir(parents=True, exist_ok=True)
    records = []
    for kind,(n,count) in GROUPS.items():
        for i in range(n):
            test = i >= n//2
            split = "test" if test else "dev"
            index = (i % 5) + (5 if test else 0)
            target = OUT / f"{kind}-{split}-{i+1:02d}.{'jpg' if kind=='photo' else 'pdf'}"
            c,buf = pdf_buffer()
            rows = []
            for page in range(count):
                c.setPageSize((W,H))
                rows.append(one_page(c,kind,index,page,test,target))
                c.showPage()
            if kind == "damaged":
                target.write_bytes(b"%PDF-1.7\n1 0 obj << /Type /Catalog /Pages 2 0 R")
            elif kind != "photo":
                c.save()
                if kind == "encrypted":
                    with pikepdf.Pdf.open(io.BytesIO(buf.getvalue())) as doc:
                        doc.save(target,encryption=pikepdf.Encryption(owner="fixture-owner",user="fixture",R=6))
                else:
                    target.write_bytes(buf.getvalue())
            records.append(dict(path=target.name,kind=kind,split=split,pages=rows))
        print(kind,n,"files",count*n,"pages",flush=True)
    (OUT/"manifest.json").write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf-8")
    print(len(records),"files,",sum(len(row["pages"]) for row in records),"pages")


if __name__ == "__main__":
    generate()
