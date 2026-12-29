"""Create the original two-page example shared by the three tools."""
import io
from pathlib import Path
import numpy as np
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from reportlab.lib.utils import ImageReader
from PIL import Image,ImageDraw,ImageFont

root=Path(__file__).resolve().parents[1]/"fixtures"
root.mkdir(exist_ok=True)
font=next(p for p in [Path("/mnt/c/Windows/Fonts/msyh.ttc"),Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc")] if p.exists())
pdfmetrics.registerFont(TTFont("YaHei",str(font)))
c=Canvas(str(root/"demo.pdf"),pagesize=(595,842),invariant=1)
c.setTitle("校园图书馆春季阅读观察")
def label(x,y,text,size=12,color="#213451"):
    c.setFont("YaHei",size)
    c.setFillColor(color)
    c.drawString(x,842-y,text)

blue="#1559D7"
label(49,60,"CAMPUS    /    校园阅读观察                                      2026    春季刊",10,blue)
label(49,130,"图书馆里的春天",31)
label(49,160,"从三个月的借阅记录看同学们的阅读选择",14,"#516177")
label(49,226,"01    三月起，夜间借阅量持续增加",17,blue)
for i,line in enumerate(["本学期，图书馆将一楼阅览室的闭馆时间延后了一小时。三月至五月，晚间",
                         "借阅量从 320 册增加到 480 册，增幅为 50%。读者留言中，增加座位和补充",
                         "科普读物是出现频率最高的两条建议。"]):
    label(49,263+i*24,line)
label(49,382,"02    各月借阅记录",17,blue)
c.setLineWidth(.7)
c.setStrokeColor("#90a9cc")
for y in range(419,580,40): c.line(49,842-y,546,842-y)
for x in [49,161,291,421,546]: c.line(x,423,x,263)
for row,values in enumerate([["月份","日间借阅","晚间借阅","合计"],["三月","1,280","320","1,600"],["四月","1,440","410","1,850"],["五月","1,520","480","2,000"]]):
    for x,s in zip([65,178,308,441],values): label(x,444+row*40,s,12,blue if not row else "#213451")
label(49,650,"下月安排",16,blue)
label(49,688,"六月每周五晚七点，新书分享会将在一楼的窗边阅读区举行。",12)
label(49,790,"教学演示资料    /    数据为虚构样例",9,"#667993")
label(517,790,"01",10,blue)
c.showPage()
rng=np.random.default_rng(288)
a=rng.normal(245,3.2,(1800,1272)).clip(0,255).astype("uint8")
im=Image.fromarray(a)
draw=ImageDraw.Draw(im)
def line(y,s,size=32):
    draw.text((113,y),s,font=ImageFont.truetype(str(font),size),fill=39)
line(110,"校园图书馆     读者来信选登",28)
line(258,"一盏靠窗的阅读灯",60)
line(388,"五月十八日，星期一",34)
for i,s in enumerate(["下午的雨一直下到傍晚。我从书架上抽了一本植物图鉴，",
"坐到窗边。图鉴里有一页讲香樟，叶片的纹路和窗外那棵",
"树上的一模一样。","",
"以前我总是匆匆借书，回到宿舍才翻开。这个学期图书馆",
"延长了开放时间，我有时能在这里看完一整章再走。","",
"希望以后还可以在窗边多放几盏阅读灯。下雨的日子里，",
"这里比教室还安静。"]):
    line(540+i*74,s,35)
line(1350,"读者编号    A20260518",29)
line(1630,"校园阅读观察     第二页     扫描示例",26)
c.drawImage(ImageReader(im),0,0,595,842)
c.save()
