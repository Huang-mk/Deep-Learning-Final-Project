"""Create de-identified pages from seeded layouts. Split *before* any rotations."""
import argparse
import json
import os
import random
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache"
PAGES = CACHE / "pages"
DEFAULT_FONTS = "C:/Windows/Fonts" if os.name == "nt" else "/mnt/c/Windows/Fonts"
FONT_DIR = Path(os.environ.get("SCANSTAR_FONTS", DEFAULT_FONTS))
SEED = 20917
SIZE = 224
LAYOUTS = 100
PER_LAYOUT = 30
cv2.setNumThreads(1)

ZH = (
    "本次课程主要介绍数据分析的基本原理，并通过实验检验不同条件下的识别效果。",
    "根据原始材料整理结果，核对每一项记录，并在表格中标注存在差异的部分。",
    "在不同光照环境下采集多组图像，依次观察噪声和色彩变化对比度的影响。",
    "双方签署文件后，请将纸质材料按顺序归档，如有调整应及时通知相关部门。",
    "本次会议讨论了预算方案和具体执行流程，确定了下一阶段的主要工作计划。",
    "参考本章节的说明，给出完整的计算过程及相应的推导依据，注意符号和单位。",
    "观察数据可以发现，同一组实验样本在不同时间段呈现出相似的变化趋势。",
    "通过信息检索与交叉验证，学习者可以不断积累经验，进一步提高分析能力。",
    "请仔细阅读下面的说明，完成相应操作后检查最终输出并提交电子版报告。",
    "按照表中列出的项目逐一填写，金额保留两位小数，提交前确认所有信息无误。",
)
EN = (
    "In this study we investigate how image quality affects the evaluation of processed materials.",
    "Each group should carefully review the following results and compare them with previous records.",
    "The probability of an observed event depends on the assumptions defined in the preceding section.",
    "Please sign and return a copy of this agreement within seven days of receiving the original.",
    "Measurements were made in a controlled environment using a range of different lighting conditions.",
    "Before submitting the final document, check that every figure has a meaningful caption.",
    "Any errors in the monthly budget should be corrected and reported to the project manager.",
    "The experiment was repeated several times to estimate the amount of variation between trials.",
    "Students are encouraged to support their conclusions with additional examples and calculations.",
)
ZH_TITLES = ("工程项目进度报告", "文档识别实验记录", "课程学习与评价", "会议纪要",
             "实训基地管理规定", "设备采购合同", "信息系统设计与实现", "费用结算清单")
EN_TITLES = ("Course Description", "Data Analysis", "Evaluation Report", "Office Memo",
             "Digital Systems", "Project Summary", "Order Details", "Revision History")


@lru_cache(maxsize=96)
def font(filename, size):
    return ImageFont.truetype(str(FONT_DIR / filename), size)


def layouts():
    """Disjoint layout seeds, with 80/10/10 split inside each document family."""
    result = {}
    for family in range(5):
        keys = list(range(family * 20, (family + 1) * 20))
        random.Random(SEED + family).shuffle(keys)
        for pos, key in enumerate(keys):
            result[key] = "train" if pos < 16 else "val" if pos < 18 else "test"
    return result


def render(template, page):
    spec = random.Random(SEED + template * 271)
    rng = random.Random(SEED + template * PER_LAYOUT + page)
    family = template // 20  # prose, 2 columns, tables, course notes, mixed figures
    width = 656
    height = spec.choice((810, 880, 928, 960))
    left = spec.randint(29, 73)
    top = spec.randint(35, 78)
    count = 2 if family == 1 else 1
    col_width = (width - left * 2 - 20 * (count - 1)) // count
    size = spec.randint(12, 18 if count == 1 else 14)
    lead = size + spec.randint(5, 11)
    title_align = spec.choice(("left", "center"))
    language = rng.choice(("zh", "zh", "mixed", "en", "en"))
    en = language == "en"
    text_type = rng.choice(("times.ttf", "arial.ttf", "cambria.ttc")) if en else rng.choice(
        ("msyh.ttc", "simsun.ttc", "simkai.ttf", "simfang.ttf", "simhei.ttf"))
    header_type = rng.choice(("arialbd.ttf", "timesbd.ttf")) if en else rng.choice(
        ("msyhbd.ttc", "simhei.ttf", "simsun.ttc"))
    body = font(text_type, size)
    title = font(header_type, min(32, size + rng.randint(7, 16)))
    subtitle = font(header_type, size + 2)
    titles = EN_TITLES if en else ZH_TITLES
    ink = rng.randint(0, 75)
    img = Image.new("L", (width, height), rng.randint(235, 255))
    draw = ImageDraw.Draw(img)
    if rng.random() < 0.45:
        draw.text((left, 10), f"Vol. {template+1}   /   20{rng.randint(13,26)}.{page+1:02d}",
                  font=font("times.ttf", 12), fill=ink+35)
        draw.line((left, 27, width-left, 27), fill=ink+70)
    if page % 5:
        label = rng.choice(titles)
        x = left if title_align == "left" else (width-draw.textlength(label, font=title)) // 2
        draw.text((x, top), label, font=title, fill=ink)
        top += title.size + rng.randint(13, 35)
    for col in range(count):
        x = left + col * (col_width + 20)
        y = top
        limit = height - rng.randint(37, 106)
        index = 0
        while y + lead < limit:
            index += 1
            if (family == 2 and index == 2) or (family == 4 and index == 3):
                # Fixed cells and random numeric entries create realistic vertical strokes.
                rows = min(rng.randint(5, 11), (limit-y)//(lead+7))
                if rows > 1:
                    cols = rng.randint(3, 6)
                    for n in range(rows + 1):
                        yy = y + n * (lead + 7)
                        draw.line((x, yy, x+col_width, yy), fill=ink+65)
                        if n == rows:
                            break
                        for j in range(cols):
                            value = f"{rng.randrange(10000)/10:.1f}"
                            if j == 0:
                                value = ("Item " if en else "项目 ") + str(n+1)
                            draw.text((x+j*col_width//cols+5, yy+3), value, font=body, fill=ink)
                    for j in range(cols + 1):
                        xx = x+j*col_width//cols
                        draw.line((xx, y, xx, yy), fill=ink+65)
                    y = yy + lead
                    continue
            if family == 4 and index == 1 and y + 95 < limit:
                for z in range(9):
                    xx = x + z*34
                    draw.rectangle((xx, y+rng.randrange(70), xx+25, y+74), fill=rng.randrange(55,195))
                y += 92
            if rng.random() < (0.65 if family == 3 else 0.23) and y + lead*2 < limit:
                draw.text((x, y), f"{index}. " + rng.choice(titles), font=subtitle, fill=ink)
                y += lead + 5
            english = en or (language == "mixed" and rng.random() < 0.32)
            lexicon = EN if english else ZH
            words = " ".join(rng.choices(lexicon, k=6)) if english else "".join(rng.choices(lexicon, k=6))
            chars = int(col_width / max(1, draw.textlength(words[:60], font=body)/60))
            lines = rng.randint(2, 6)
            for line in range(lines):
                if y + lead >= limit:
                    break
                indent = rng.choice((0, 0, 2*size)) if not line else 0
                n = int(chars * (rng.uniform(0.28, 0.87) if line == lines-1 else 0.96)) - indent//size
                if english and words.rfind(" ", 0, n) > 3:
                    n = words.rfind(" ", 0, n)
                draw.text((x+indent,y), words[:n], font=body, fill=ink)
                words = words[n:].lstrip()
                y += lead
            y += rng.randint(4, 14)
    if rng.random() < 0.6:
        draw.text((width//2-9,height-28), str(page+1), font=font("times.ttf", 14), fill=ink)
    return np.asarray(img)


def photograph(gray, seed):
    rng = np.random.default_rng(seed)
    h, w = gray.shape
    source = np.float32([[0,0],[w,0],[w,h],[0,h]])
    target = source + rng.uniform(-0.04, 0.04, (4,2)).astype("float32") * np.float32([w,h])
    H = cv2.getPerspectiveTransform(source, target)
    out = cv2.warpPerspective(gray, H, (w,h), borderMode=cv2.BORDER_REPLICATE)
    if rng.random() < 0.7:
        out = cv2.GaussianBlur(out, (5,5), rng.uniform(0.2,1.25))
    shading = cv2.resize(rng.uniform(0.61,1.10,(2,3)).astype("float32"),(w,h))
    noise = rng.standard_normal(out.shape, dtype=np.float32) * rng.uniform(0,9)
    return np.clip(out * shading + noise, 0, 255).astype("uint8")


def build(key):
    small, crops = [], []
    for page in range(PER_LAYOUT):
        image = render(key, page)
        seed = 10519 + key * PER_LAYOUT + page
        rng = random.Random(seed)
        if page % 2:
            image = photograph(image, seed)
        small.append(cv2.resize(image, (SIZE,SIZE), interpolation=cv2.INTER_AREA))
        side = rng.randrange(250,500)
        y = rng.randrange(12, image.shape[0]-side)
        x = rng.randrange(12, image.shape[1]-side)
        crops.append(cv2.resize(image[y:y+side,x:x+side], (SIZE,SIZE), interpolation=cv2.INTER_AREA))
    np.save(PAGES / f"{key:03d}.npy", np.stack((small,crops), axis=1))
    return key


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("--jobs", type=int, default=5)
    jobs = arg.parse_args().jobs
    PAGES.mkdir(parents=True, exist_ok=True)
    split = layouts()
    (CACHE / "split.json").write_text(json.dumps(split, indent=2))
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for i, key in enumerate(pool.map(build, range(LAYOUTS))):
            if (i+1) % 10 == 0:
                print("Ready", (i+1)*PER_LAYOUT, "base pages", flush=True)


if __name__ == "__main__":
    main()
