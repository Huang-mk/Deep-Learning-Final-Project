"""Font family resolution and heading inference for native PDF text."""
from collections import Counter, defaultdict
from functools import lru_cache
import re

import pypdfium2 as pdfium

# PostScript face names differ from the family names expected by Word.
_EAST = {
    "simsun": "宋体", "simsunextb": "SimSun-ExtB", "nsimsun": "新宋体",
    "stsong": "华文宋体", "stzhongsong": "华文中宋", "stxihei": "华文细黑",
    "kaiti": "楷体", "simkai": "楷体", "stkaiti": "华文楷体",
    "fangsong": "仿宋", "simfang": "仿宋", "stfangsong": "华文仿宋",
    "simhei": "黑体", "stheiti": "华文黑体", "heiti": "黑体",
    "microsoftyahei": "微软雅黑", "msyh": "微软雅黑", "yahei": "微软雅黑",
    "microsoftyaheiui": "Microsoft YaHei UI", "microsoftjhenghei": "微軟正黑體",
    "dengxian": "等线", "pingfangsc": "PingFang SC", "pingfangtc": "PingFang TC",
    "sourcehansanssc": "思源黑体 CN", "sourcehanserifsc": "思源宋体 CN",
    "notosanscjksc": "Noto Sans CJK SC", "notoserifcjksc": "Noto Serif CJK SC",
    "notosanssc": "Noto Sans SC", "notoserifsc": "Noto Serif SC",
    "stliti": "华文隶书", "lisu": "隶书", "youyuan": "幼圆",
    "fzxiaobiaosongb06": "方正小标宋简体", "fzfangsongz02": "方正仿宋简体",
}
_LATIN = {
    "times": "Times New Roman", "timesnewroman": "Times New Roman", "timesroman": "Times New Roman",
    "nimbusromno9l": "Times New Roman", "nimbusroman": "Times New Roman",
    "courier": "Courier New", "couriernew": "Courier New", "nimbusmonl": "Courier New",
    "helvetica": "Arial", "helveticaneue": "Arial", "nimbussanl": "Arial",
    "arial": "Arial", "arialnarrow": "Arial Narrow", "arialblack": "Arial Black",
    "palatino": "Palatino Linotype", "palatinolinotype": "Palatino Linotype",
    "bookantiqua": "Book Antiqua", "cambria": "Cambria", "cambriamath": "Cambria Math",
    "calibri": "Calibri", "calibrilight": "Calibri Light", "segoeui": "Segoe UI",
    "aptosdisplay": "Aptos Display", "lucidasansunicode": "Lucida Sans Unicode",
    "liberationsans": "Liberation Sans", "liberationserif": "Liberation Serif",
    "dejavusans": "DejaVu Sans", "dejavuserif": "DejaVu Serif", "dejavusansmono": "DejaVu Sans Mono",
}
_FACE = re.compile(r"(?i)(?:[-, ]?(?:bold(?:italic|oblique)?|italic|oblique|regular|semibold|"
                   r"heavy|demibold|medium)|-(?:roman|book|regu|medi|ital|boldital|mediital|reguital)|(?:PS)?MT|(?<=Roman)PS|"
                   r"[-_]?(?:gb2312|gbk|gb1|identity-h|uniGB-UCS2-H)|-\d)$")


@lru_cache(512)
def font_names(name):
    """Return the Latin and East Asian families, including named CJK punctuation."""
    name = re.sub(r"^[A-Z]{6}\+", "", name).strip()
    while name:
        base = _FACE.sub("", name)
        if name == base:
            break
        name = base
    key = re.sub(r"[-_ ]", "", name).casefold()
    if key in _EAST or re.search(r"[\u3400-\u9fff]", name):
        family = _EAST.get(key, name)
        return family, family
    if re.fullmatch(r"cm(?:r|ti|bx|sl|ss|tt|mi)\d+", key):
        name = "Courier New" if key.startswith("cmtt") else "Arial" if key.startswith("cmss") else "Times New Roman"
    elif key in _LATIN:
        name = _LATIN[key]
    elif not name or re.match(r"(?i)^(?:AdvPS|CIDFont|Wingdings|Webdings|Symbol|[0-9])", name):
        # Symbol fonts have already been decoded to Unicode.
        name = "Calibri"
    return name, "宋体"


def mark_stroked_text(src, index, glyphs):
    """Detect PDF fill-and-stroke text, often used for bold Chinese headings.

    pdfminer reports the font and paint colours, but not the text render mode.
    PDFium's ink boxes may be much shorter than the em box (e.g. 一).
    """
    if not glyphs:
        return
    rows = defaultdict(list)
    raw = pdfium.raw
    try:
        with pdfium.PdfDocument(src) as pdf:
            page = pdf[index]
            if page.get_rotation():
                return
            left, _, _, top = page.get_bbox()
            for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=1):
                if raw.FPDFTextObj_GetTextRenderMode(obj) == raw.FPDF_TEXTRENDERMODE_FILL_STROKE:
                    x, y, r, d = obj.get_bounds()
                    mid = top-(y+d)/2
                    rows[int(mid//12)].append((x-left, r-left, mid))
    except (pdfium.PdfiumError, ValueError, OverflowError):
        return
    if not rows:
        return
    for c in glyphs:
        x, y, r, d = c["bbox"]
        if d-y > 200 or not c["text"].strip():
            continue
        if any(y <= mid <= d and (l <= (x+r)/2 <= right or x < (l+right)/2 < r)
               for row in range(int(y//12), int(d//12)+1) for l,right,mid in rows.get(row, ())):
            c["stroked"] = True


def body_size(lines):
    """A long body paragraph has more weight than a few short display lines."""
    counts = Counter()
    for b in lines:
        if b.get("source") != "pdf" or b.get("tag_level") or b.get("on_color"):
            continue
        style = b.get("style", {})
        size = style.get("size")
        if size:
            counts[round(2*size)/2] += len(b["text"].strip()) * (1 if style.get("bold") else 2)
    return counts.most_common(1)[0][0] if counts else None


_NUMBERED = re.compile(r"^(?:第[零一二三四五六七八九十百千万\d]+[章节篇部]|"
                       r"[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)]|"
                       r"\d{1,2}[、.．](?!\d)|(?:\d{1,2}\.)+\d{1,2}(?=\s|[\u3400-\u9fff])|"
                       r"(?:section|chapter)\s+\d+\b)", re.I)
_ROMAN = re.compile(r"^[IVX]{1,6}\.\s*[A-Z][A-Z &-]{2,}$")
_LETTER = re.compile(r"^[A-Z]\.\s+[A-Z][a-z]")


def is_heading(b, standard):
    text, style = b["text"].strip(), b["style"]
    if b.get("tag_level"):
        return True
    if not (1 <= len(text) < 145) or not any(c.isalpha() for c in text):
        return False
    ratio = style["size"]/max(1, standard)
    if ratio >= 1.28 or (style.get("bold") and ratio >= 1.08):
        return True
    if len(text) > 68 or text.endswith(("。", "，", "；", "！", "？", ".", ",", ";", "!", "?")):
        return False
    if _ROMAN.match(text) or (_LETTER.match(text) and style.get("italic")):
        return True
    if _NUMBERED.match(text) and (style.get("bold") or ratio > 1.04 or text.startswith("第")):
        return True
    return ratio >= 1.15 and len(text) <= 48


def rank_headings(blocks):
    """Assign consistent Word levels, keeping explicit PDF tags authoritative."""
    headings = [b for b in blocks if b["type"] == "heading" and b.get("source") == "pdf"]

    def rank_key(b):
        # Some typesetters distinguish subheads only by numbering/italics.
        text = b.get("source_text", b["text"]).strip()
        minor = bool((_LETTER.match(text) and b["style"].get("italic"))
                     or re.match(r"^[（(][一二三四五六七八九十]+[）)]", text))
        size = b["style"]["size"]
        if _ROMAN.match(text):
            # Small caps are often encoded as two point sizes. The ratio of
            # capitals varies with the title, but the level stays the same.
            size = max((r["style"]["size"] for r in b.get("runs", []) if r["text"].strip()), default=size)
        return -round(size*2), minor

    levels = sorted({rank_key(b) for b in headings})
    ranks = {key: min(i+1, 6) for i,key in enumerate(levels)}
    for b in headings:
        b["level"] = b.get("tag_level") or ranks[rank_key(b)]
