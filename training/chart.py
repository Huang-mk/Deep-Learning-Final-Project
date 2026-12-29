"""Draw plots using the exported experiment results alone."""
import json
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "reports" / "orientation"
data = json.loads((REPORT/"history.json").read_text())
test = json.loads((REPORT/"onnx.json").read_text())
history = data["history"]
navy, blue, teal, gray = "#162f58", "#265de8", "#078672", "#556986"
svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1440 634" width="1440" height="634">',
       '<rect width="1440" height="634" fill="#fff"/>',
       '<g font-family="Segoe UI, Microsoft YaHei, sans-serif">']


def text(x,y,content,size=18,color=navy,anchor="start",bold=False):
    weight = 700 if bold else 400
    svg.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}"'
               f' fill="{color}" font-weight="{weight}">{content}</text>')


def line(x1,y1,x2,y2,color="#dce5ee",width=1):
    svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}"/>')


def plot(left,title,key,lo,hi,percent=False):
    top, width, height = 228, 340, 245
    text(left,176,title,23,bold=True)
    for i in range(5):
        y = top + height - i/4*height
        value = lo + i/4*(hi-lo)
        label = f"{value:.0%}" if percent else f"{value:.2f}"
        line(left,y,left+width,y)
        text(left-12,y+6,label,15,gray,"end")
    for num,row in enumerate(history):
        x = left + num*width/(len(history)-1)
        text(x,500,row["epoch"],15,gray,"middle")
    text(left+width/2,533,"训练轮次",16,gray,"middle")
    for prefix,color in [("train",blue),("val",teal)]:
        values = [a[prefix+"_"+key] for a in history]
        points = [(left+i*width/(len(history)-1),top+height*(hi-v)/(hi-lo)) for i,v in enumerate(values)]
        curve = " ".join(f"{x:.2f},{y:.2f}" for x,y in points)
        svg.append(f'<polyline points="{curve}" stroke="{color}" fill="none" stroke-width="3"/>')
        for x,y in points:
            svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.6" fill="{color}"/>')


text(54,60,"文档方向分类  ·  MobileNetV3-Small",34,bold=True)
text(54,98,"合成数据按模板分组  /  训练 9,600  ·  验证 1,200  ·  测试 1,200",19,gray)
for x,label,color in [(756,"训练",blue),(848,"验证",teal)]:
    line(x,90,x+25,90,color,4)
    text(x+32,96,label,17,gray)
text(1374,66,f'{test["accuracy"]:.2%}',39,blue,"end",True)
text(1374,99,"ONNX 整页测试准确率",18,gray,"end")
line(55,126,1384,126)
acc_min = min(v[p+"_accuracy"] for v in history for p in ("train","val"))
high = max(v[p+"_loss"] for v in history for p in ("train","val"))
plot(90,"分类准确率","accuracy",min(.76, int(acc_min*25)/25),1,True)
plot(550,"交叉熵损失","loss",0,(int(high*5)+1)/5)
text(992,176,"测试集混淆矩阵",23,bold=True)
text(1220,533,"列为预测角度，行为真实角度",16,gray,"middle")
for row,entries in enumerate(test["confusion"]):
    x0,y0 = 1070,227
    text(x0-16,y0+row*64+37,f"{row*90}°",17,gray,"end")
    text(x0+row*76+37,y0-11,f"{row*90}°",17,gray,"middle")
    for col,value in enumerate(entries):
        x,y = x0+col*76,y0+row*64
        fill = blue if value else "#edf3fb"
        svg.append(f'<rect x="{x}" y="{y}" width="72" height="60" fill="{fill}" rx="4"/>')
        text(x+36,y+37,value,20,"white" if value else gray,"middle",True)
line(55,566,1384,566)
text(54,606,f'第 {data["best_epoch"]} 轮为验证集最优权重。训练使用标签平滑，验证使用硬标签。此图仅反映合成样本表现。',17,gray)
svg.append("</g></svg>")
(REPORT/"training.svg").write_text("\n".join(svg),encoding="utf8")
