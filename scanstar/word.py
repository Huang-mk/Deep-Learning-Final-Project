"""Editable Word export from the same block text that the user corrected."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache
from collections import Counter
from itertools import groupby
from pathlib import Path
from statistics import median

from docx import Document
from docx.enum.section import WD_SECTION_START, WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from .paragraph import probability
from . import shapes, typography


def _safe(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)


def _box(b):
    return b.get("layout_bbox", b["bbox"])


def _dimensions(page):
    return page.get("layout_width", page["width"]), page.get("layout_height", page["height"])


def _clamp(v, low, high):
    return max(low, min(high, v))


def _field(element, tag, **values):
    dst = element.find(qn("w:"+tag))
    if dst is None:
        dst = OxmlElement("w:"+tag)
        element.append(dst)
    for key, value in values.items():
        dst.set(qn("w:"+key), str(value))
    return dst


def _font(run, style, size, on_color=False):
    latin, east = typography.font_names(_safe(style.get("font", "")))
    run.font.name = latin
    _field(run._element.get_or_add_rPr(), "rFonts", eastAsia=east, cs=latin)
    run.font.size = Pt(round(_clamp(size, 4, 144)*2)/2)
    run.bold = bool(style.get("bold"))
    run.italic = bool(style.get("italic"))
    color = style.get("color", "000000")
    # White text previously printed on a filled shape would disappear in Word.
    if re.fullmatch("[0-9A-Fa-f]{6}", color):
        if not on_color and min(bytes.fromhex(color)) > 210:
            color = "242424"
        run.font.color.rgb = RGBColor.from_string(color)


def _size(b, scale):
    _, y, _, d = _box(b)
    s = b.get("style", {}).get("size") or .9*(d-y)
    if b["type"] == "heading":
        return _clamp(s*scale, 12, 38)
    if b["type"] in {"header", "footer"}:
        return _clamp(s*scale, 7, 11)
    return _clamp(s*scale, 6.5, 24)


def _edited_runs(runs,text,style):
    """Preserve unchanged font spans and tab stops without resurrecting deleted text."""
    old="".join(r["text"] for r in runs)
    if not old or len(runs)==1 or len(old)*len(text)>2000000:
        return [{"text":text,"style":style}]
    index=[i for i,r in enumerate(runs) for _ in r["text"]]
    result=[]
    for op,i,j,k,l in SequenceMatcher(None,old,text,autojunk=False).get_opcodes():
        if op=="equal":
            for slot,chars in groupby(range(i,j),key=index.__getitem__):
                part={**runs[slot],"text":"".join(old[t] for t in chars)}
                if part["text"]!=runs[slot]["text"]:
                    part.pop("extra",None)
                result.append(part)
        elif k<l:
            result.append({"text":text[k:l],"style":runs[index[min(i,len(old)-1)]]["style"]})
    return result


@lru_cache(32)
def _measure_font(name,bold,italic):
    from PIL import ImageFont
    stem={"Calibri":"calibri","Arial":"arial","Times New Roman":"times",
          "Courier New":"cour","Cambria":"cambria","Palatino Linotype":"pala",
          "Georgia":"georgia","Verdana":"verdana","Consolas":"consola",
          "Segoe UI":"segoeui"}.get(name)
    if not stem:
        return None
    mac = Path("/System/Library/Fonts/Supplemental")
    if mac.is_dir():
        family = {"Calibri":"Arial", "Cambria":"Times New Roman", "Consolas":"Courier New",
                  "Segoe UI":"Arial", "Palatino Linotype":"Times New Roman"}.get(name,name)
        style = (" Bold" if bold else "") + (" Italic" if italic else "")
        try:
            return ImageFont.truetype(str(mac/(family+style+".ttf")),100)
        except OSError:
            return None
    suffix=("z" if stem in ("calibri","cambria","consola","georgia","verdana","segoeui") else "bi") if bold and italic else (
        "b" if bold else "i" if italic else "")
    if stem in ("arial","times","cour","segoeui") and suffix=="b":
        suffix="bd"
    try:
        return ImageFont.truetype("/mnt/c/Windows/Fonts/"+stem+suffix+".ttf",100)
    except OSError:
        return None


def _runs(p, block, scale, prefix="", tab_origin=None, fit=False):
    if block.get("math"):
        from .equations import write_equation
        if write_equation(p, block, scale):
            return
    text = block["text"]
    runs = block.get("runs") or []
    changed = not runs or "".join(r["text"] for r in runs) != text
    if changed:
        runs = _edited_runs(runs,text,block.get("style", {}))
    for i, r in enumerate(runs):
        if tab_origin is not None and "tab_to" in r:
            p.paragraph_format.tab_stops.add_tab_stop(Pt((r["tab_to"]-tab_origin)*scale))
            p.add_run().add_tab()
            continue
        run = p.add_run(_safe((prefix if not i else "") + r["text"]))
        style = r["style"]
        if block["type"] == "heading" and "bold" not in style:
            style = {**style, "bold": True}
        size = style.get("size", 0) * scale or _size(block, scale)
        if tab_origin is not None:
            props = run._element.get_or_add_rPr()
            if r.get("extra"):
                tracking = r["extra"]*scale/max(1, len(r["text"]))
                _field(props, "spacing", val=round(20*_clamp(tracking, -1, 3)))
            # Unicode's large black circle is much larger than its Wingdings bullet.
            if r["text"] == "⚫" and "Wingdings" in style.get("font", ""):
                _field(props, "position", val=round(size*.3))
                size *= .63
        _font(run, style, size, bool(block.get("on_color") or block.get("over_art")))
        if style.get("rise"):
            _field(run._element.get_or_add_rPr(), "position", val=round(2*style["rise"]*scale))
        if (fit and r.get("extent") and not changed and run.text
                and re.fullmatch(r"[\x20-\u024f\u2000-\u206f]+",run.text)):
            font=_measure_font(run.font.name, bool(run.bold),bool(run.italic))
            if font:
                measured=font.getlength(run.text)*run.font.size.pt/100.
                delta=(r["extent"]*scale*.988-measured)/len(run.text)
                _field(run._element.get_or_add_rPr(),"spacing",val=round(20*_clamp(delta,-size*.22,size*.25)))
        if changed and block.get("on_color"):
            # A corrected white label may extend beyond its original ribbon.
            _field(run._element.get_or_add_rPr(), "shd", val="clear", fill=block["on_color"])


def _separator(previous, current):
    """Word reflows Latin words with spaces and Chinese without artificial spaces."""
    a, b = previous.rstrip(), current.lstrip()
    if not a or not b or a.endswith(("-", "‐", "/", "—")):
        return ""
    if re.search(r"[\u3000-\u9fff\uff00-\uffef]", a[-1]+b[0]):
        return ""
    return " "


def _continue(previous, current, right, *, use_model=True):
    if previous.get("equation") or current.get("equation"):
        return False
    if previous["type"] not in {"text", "list"} or current["type"] != "text":
        return False
    if previous.get("column") != current.get("column"):
        return False
    a, b = _box(previous), _box(current)
    ha, hb = a[3]-a[1], b[3]-b[1]
    if min(ha,hb)<=0:
        return False
    if previous.get("source")==current.get("source")=="pdf":
        # Geometry alone can join an indented quotation or a code sample to
        # the preceding prose. Check dominant faces before consulting the model.
        sa, sb = previous.get("style", {}), current.get("style", {})
        if sa.get("font") and sb.get("font"):
            if typography.font_names(sa["font"]) != typography.font_names(sb["font"]):
                return False
            if abs(sa.get("size", ha)-sb.get("size", hb)) > max(.75, .08*ha):
                return False
        if previous["type"] != "list":
            shift = b[0]-a[0]
            if abs(shift) > 3*ha or (abs(shift) > .55*ha and
                    previous["text"].rstrip().endswith(("。", "！", "？", ".", "!", "?", ":", "："))):
                return False
    if use_model and previous.get("source")==current.get("source")=="pdf" and -.32*ha<=b[1]-a[3]<=2*ha:
        if abs(b[0]-a[0])<=5*ha and max(a[0],b[0])<min(a[2],b[2]):
            score=probability(a,b,previous["text"],current["text"],right)
            if score is not None and (score<.3 or score>.75):
                return score>.75
    near_end = a[2] >= right-max(2*ha, .09*(right-a[0]))
    gap_limit = 1.15 if near_end or current["text"][:1].islower() else .82
    if min(ha, hb) < .63 * max(ha, hb) or not -.32*ha <= b[1]-a[3] <= gap_limit*ha:
        return False
    if not -2.5*ha <= b[0]-a[0] <= 1.5*ha:
        return False
    if not near_end and (a[2]-a[0] < .62*(right-a[0]) or previous["text"].endswith(("。", "！", "？", ".", ":", "："))):
        return False
    return True


def _paragraph_groups(blocks, right):
    group = []
    for b in blocks:
        # Only the first line may have its own indent. A fresh inset in
        # the middle of a paragraph is a strong boundary even on a dense page.
        new_indent = (len(group) >= 2 and b.get("source") == "pdf" and
                      abs(_box(b)[0]-_box(group[-1])[0]) > max(3, .5*(_box(b)[3]-_box(b)[1])))
        if group and (new_indent or not _continue(group[-1], b, right)):
            yield group
            group = []
        group.append(b)
    if group:
        yield group


def _format(p, before=0):
    f = p.paragraph_format
    f.space_before = Pt(max(before, 0))
    f.space_after = Pt(0)
    f.line_spacing = 1.
    f.keep_with_next = False
    f.keep_together = False
    f.widow_control = False
    _field(p._p.get_or_add_pPr(), "snapToGrid", val="0")
    return f


def _paragraph_style(b):
    if b["type"] == "heading":
        return "Heading " + str(b.get("level", 2))
    return "List Paragraph" if b["type"] == "list" else "Normal"


def _text_paragraph(doc, group, scale, left, width, before):
    b = group[0]
    p = doc.add_paragraph(style=_paragraph_style(b))
    fmt = _format(p, before)
    if len(group) > 1:
        leading = median((_box(b)[1]-_box(a)[1])*scale for a, b in zip(group, group[1:]))
        fmt.line_spacing = Pt(_clamp(leading, 6, 32))
        fmt.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
    starts = [(_box(line)[0]-left)*scale for line in group]
    ends = [(_box(line)[2]-left)*scale for line in group]
    centers = [(x+r)/2 for x,r in zip(starts,ends)]
    if (max(ends)-min(starts) < .9*width and min(starts) > .05*width
            and max(abs(mid-width/2) for mid in centers) < min(10, width*.025)):
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        shift = 2*median(centers)-width
        fmt.left_indent = Pt(max(0, shift))
        fmt.right_indent = Pt(max(0, -shift))
    elif min(starts) > .5*width and min(ends) > width*.78 and max(ends)-min(ends) <= 3:
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        fmt.right_indent = Pt(max(0, width-max(ends)))
    else:
        margin = _clamp(median(starts[1:] or starts), 0, max(0, width-1))
        fmt.left_indent = Pt(margin)
        fmt.first_line_indent = Pt(_clamp(starts[0]-margin, -margin, max(0, width-margin-1)))
        if len(group) > 1 and b.get("source") == "pdf":
            # Use the widest source line, never a short final line, to infer
            # the right inset. Allow small changes in substituted font widths.
            slack = max(4, .025*(max(ends)-min(starts)))
            inset = width-max(ends)-slack
            if inset > 4:
                fmt.right_indent = Pt(inset)
            if (len(group) >= 3 and max(ends[:-1])-min(ends[:-1]) < 2
                    and max(starts[1:])-min(starts[1:]) < 2):
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for n, line in enumerate(group):
        prefix = _separator(group[n-1]["text"], line["text"]) if n else ""
        _runs(p, line, scale, prefix)
    return p


def _table(doc, block, width, scale, *, positioned=False, indent=None):
    if block.get("positioned_grid"):
        block={**block,**block["positioned_grid"]}
    borderless=bool(block.get("borderless"))
    native = bool(block.get("row_heights"))
    styles = block.get("cell_styles", {})
    painted = any("borders" in style for style in styles.values())
    rows = [_safe(row).split("\t") for row in block["text"].split("\n")]
    count, cols = len(rows), max(len(r) for r in rows)
    if count > 500 or cols > 60 or count*cols > 8000:
        raise ValueError("表格行列数超出可编辑范围，请检查制表符与换行。")
    for row in rows:
        row.extend([""]*(cols-len(row)))
    table = doc.add_table(rows=count, cols=cols)
    table.style = "Normal Table" if borderless or painted else "Table Grid"
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    props = table._tbl.tblPr
    # Native text carries the original padding. An extra default cell margin
    # can push the last full-width glyph of a tight Chinese line to a new row.
    cell_margin = 0 if native or borderless else 30
    if positioned or indent is not None:
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        offset = _box(block)[0]*scale if positioned else indent
        _field(props, "tblInd", w=round(offset*20)+cell_margin, type="dxa")
        _field(props, "tblW", w=round(width*20), type="dxa")
    if not painted and (block.get("border_color") or (positioned and not borderless)):
        borders = _field(props, "tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            _field(borders, side, val="single", sz=4 if positioned else 5,
                   color=block.get("border_color","000000"))
    margins = _field(props, "tblCellMar")
    for side, size in (("left", 60), ("right", 60), ("top", 28), ("bottom", 28)):
        if native or positioned:
            size = cell_margin if side in ("left","right") else 0
        _field(margins, side, w=size, type="dxa")
    ratios = block.get("widths", [])
    if len(ratios) != cols:
        ratios = [1]*cols
    total = sum(ratios) or 1
    widths = [width*r/total for r in ratios]
    for j, col in enumerate(table.columns):
        col.width = Pt(widths[j])
    # Cache cell references once. Repeated table.cell() scans the whole table.
    grid = [list(r.cells) for r in table.rows]
    for row in grid:
        for j, cell in enumerate(row):
            cell.width = Pt(widths[j])
    covered, last_rows = set(), {}
    for i, j, ei, ej in block.get("merges", []):
        if not (0 <= i <= ei < count and 0 <= j <= ej < cols):
            continue
        merged = {(a, b) for a in range(i, ei+1) for b in range(j, ej+1)} - {(i, j)}
        if any(rows[a][b].strip() for a, b in merged):
            continue  # A correction may have filled in a formerly merged cell.
        grid[i][j] = grid[i][j].merge(grid[ei][ej])
        last_rows[i,j] = ei
        covered.update(merged)
    fontsize = _clamp(block.get("style", {}).get("size", 10/scale)*scale, 6, 12)
    _, top, _, bottom = _box(block)
    row_height = _clamp((bottom-top)*scale/count, fontsize*1.2, fontsize*3)
    heights = block.get("row_heights", [])
    alignments = {"left": WD_ALIGN_PARAGRAPH.LEFT, "right": WD_ALIGN_PARAGRAPH.RIGHT,
                  "center": WD_ALIGN_PARAGRAPH.CENTER}
    vertical = {"top": WD_CELL_VERTICAL_ALIGNMENT.TOP, "bottom": WD_CELL_VERTICAL_ALIGNMENT.BOTTOM}
    for i, row in enumerate(rows):
        # Let Word grow rows if the edited content wraps.
        natural = heights[i]*scale if i < len(heights) else row_height
        # Word adds the border thickness to each row, Writer includes it
        # in the height. Split the half-point difference between renderers.
        allowance=.25 if positioned and not borderless else 0
        minimum = fontsize * (1.08 if positioned and heights else 1.2)
        table.rows[i].height = Pt(_clamp(natural-allowance, minimum, 400 if heights else fontsize*5))
        for j, text in enumerate(row):
            if (i, j) in covered:
                continue
            cell = grid[i][j]
            style = styles.get(f"{i},{j}", {"bold": i == 0})
            fill = style.get("fill")
            # Vertical merges retain one XML cell per row. The side borders
            # and shading continue down the span, the bottom rule ends it.
            last = last_rows.get((i, j), i)
            for k in range(i, last+1):
                tc = grid[k][j]._tc.get_or_add_tcPr()
                for side, (weight, color) in style.get("borders", {}).items():
                    if (side == "top" and k > i) or (side == "bottom" and k < last):
                        continue
                    _field(_field(tc, "tcBorders"), side, val="single",
                           sz=_clamp(round(weight*scale*8), 2, 96), color=color)
                if fill:
                    _field(tc, "shd", val="clear", fill=fill)
            cell.vertical_alignment = vertical.get(style.get("vertical"), WD_CELL_VERTICAL_ALIGNMENT.CENTER)
            p = cell.paragraphs[0]
            _format(p)
            if style.get("align") in alignments:
                p.alignment = alignments[style["align"]]
            elif len(text) < 15:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            size = _clamp(style.get("size", fontsize/scale)*scale, 6, 22)
            if not native and text and re.fullmatch(r"[\u3400-\u9fff]{1,4}",text) and not block.get("merges"):
                size=min(size,max(6,(widths[j]-6.5)/len(text)))
            runs = style.get("runs", [])
            if native or positioned:
                # Restore only original line breaks. A corrected cell always
                # uses the submitted text, even if it needs an extra line.
                original = "".join(r["text"] for r in runs) or "\n".join(style.get("lines", []))
                if original and original.replace("\n", " ").strip() == text:
                    text = original
                for prop in ("autoSpaceDE","autoSpaceDN"):
                    _field(p._p.get_or_add_pPr(), prop, val=0)
                if style.get("align") in ("left","right"):
                    pad=Pt(max(0,style.get("padding",0)*scale-cell_margin/20))
                    if style["align"]=="left":
                        p.paragraph_format.left_indent=pad
                    else:
                        p.paragraph_format.right_indent=pad
                if positioned:
                    largest = max((r["style"]["size"]*scale for r in runs), default=size)
                    p.paragraph_format.line_spacing = Pt(max(largest*1.08, min(largest*1.28,
                                                       (natural-1)/(1+text.count("\n")))))
            if runs:
                _runs(p, dict(type="text", text=text, runs=runs, style=style, on_color=fill), scale)
            else:
                _font(p.add_run(text), style, size, bool(fill))
            if native and re.search(r"[\u3400-\u9fff]", text):
                # PDF advances can be slightly narrower than Word's half-point
                # font sizes. Fit tight full-width lines without reducing the font.
                available = cell.width.pt - (0 if borderless else 2)
                if style.get("align") in ("left", "right"):
                    available -= style.get("padding", 0)*scale
                for run in p.runs:
                    line = run.text.rstrip("\n")
                    if not re.fullmatch(r"[\u3000-\u30ff\u3400-\u9fff\uff01-\uff60]+", line):
                        continue
                    delta = available/len(line)-run.font.size.pt
                    if -.15*size <= delta < 0:
                        _field(run._element.get_or_add_rPr(), "spacing", val=round(max(-1., delta)*20))
    _field(table.rows[0]._tr.get_or_add_trPr(), "tblHeader", val="true")


def _spacer(p):
    _format(p).line_spacing = Pt(1)
    return p


def _write_group(doc, group, scale, left, width, before, max_height):
    b = group[0]
    x, y, r, d = _box(b)
    if b["type"] == "table":
        if before > 1:
            _spacer(doc.add_paragraph()).paragraph_format.space_before = Pt(before-1)
        if b.get("row_heights") or b.get("positioned_grid"):
            actual = min(width, (r-x)*scale)
            _table(doc, b, actual, scale, indent=_clamp((x-left)*scale, 0, width-actual))
        else:
            _table(doc, b, min(width, max((r-x)*scale, width*.47)), scale)
    elif b["type"] == "image":
        p = doc.add_paragraph()
        _format(p, before)
        ratio = b.get("aspect", (r-x)/max(1,d-y))
        actual = max(1, min((r-x)*scale, width, min(max_height,(d-y)*scale)*ratio))
        indent = _clamp((x-left)*scale, 0, width-actual)
        p.paragraph_format.left_indent = Pt(indent)
        p.add_run().add_picture(b["image_path"], width=Pt(actual))
    else:
        _text_paragraph(doc, group, scale, left, width, before)


def _column_section(doc, count, widths=None, gap=18):
    section = doc.add_section(WD_SECTION_START.CONTINUOUS)
    _spacer(doc.paragraphs[-1])
    cols=_field(section._sectPr, "cols", num=count, space=round(gap*20), equalWidth=int(not widths))
    for node in list(cols):
        cols.remove(node)
    if widths:
        for i,w in enumerate(widths):
            col=OxmlElement("w:col")
            col.set(qn("w:w"),str(round(w*20)))
            col.set(qn("w:space"),str(round(gap*20) if i==0 else 0))
            cols.append(col)


def _body(doc, blocks, scale, left, width, height, start):
    if not blocks:
        _spacer(doc.add_paragraph())
        return
    end = start
    idx = 0
    while idx < len(blocks):
        if "column" in blocks[idx]:
            last = idx
            while last < len(blocks) and "column" in blocks[last]:
                last += 1
            pair = blocks[idx:last]
            columns = [[b for b in pair if b["column"] == col] for col in (0, 1)]
            if not all(columns):
                # A repeating header/footer can take an entire column out
                # of this segment. Preserve the remaining fields at their x.
                for group in _paragraph_groups(pair, left+width/scale):
                    before = _clamp((_box(group[0])[1]-end)*scale-2, 0, 72)
                    _write_group(doc, group, scale, left, width, before, height)
                    end = max(end, _box(group[-1])[3])
                idx = last
                continue
            section_top = end
            if idx and blocks[idx-1]["type"] in {"heading", "text", "list"}:
                # A gap below a spanning paragraph belongs to both columns.
                # Writer moves the whole section down by the left paragraph's
                # spacing, then applies the right paragraph's spacing again.
                # Store the shared gap once outside the column section.
                first = min((col[0] for col in columns), key=lambda b: _box(b)[1])
                top = _box(first)[1]
                leading = .25*(_size(blocks[idx-1], scale) + _size(first, scale))
                gap = _clamp((top-end)*scale-leading, 0, 72)
                doc.paragraphs[-1].paragraph_format.space_after = Pt(gap)
                section_top = max(end, top)
            split=(min(_box(b)[0] for b in columns[1])-left)*scale
            gap=_clamp(split-(max(_box(b)[2] for b in columns[0])-left)*scale,8,28)
            widths=[split-gap,width-split]
            if min(widths)<.13*width:
                widths=[(width-18)/2]*2
                gap=18
            _column_section(doc,2,widths,gap)
            for col, segment in enumerate(columns):
                if col:
                    _spacer(doc.add_paragraph()).add_run().add_break(WD_BREAK.COLUMN)
                x = min(_box(b)[0] for b in segment)
                right = max(_box(b)[2] for b in segment)
                previous = section_top
                for group in _paragraph_groups(segment, right):
                    before = _clamp((_box(group[0])[1]-previous)*scale-2, 0, 28)
                    _write_group(doc, group, scale, x, widths[col], before, height)
                    previous = _box(group[-1])[3]
                end = max(end, previous)
            _column_section(doc, 1)
        else:
            last = idx
            while last < len(blocks) and "column" not in blocks[last]:
                last += 1
            for group in _paragraph_groups(blocks[idx:last], left+width/scale):
                before = _clamp((_box(group[0])[1]-end)*scale-2, 0, 72)
                _write_group(doc, group, scale, left, width, before, max(1, height-before-10))
                end = max(end, _box(group[-1])[3])
        idx = last


def _margin_key(page, b):
    if b["type"] not in {"text", "header", "footer"} or len(b["text"]) > 100:
        return None
    h = _dimensions(page)[1]
    _, y, _, d = _box(b)
    role = "header" if d < h*.09 else "footer" if y > h*.90 else ""
    if role:
        return (role, re.sub(r"\d+", "#", b["text"].strip()))
    return None


def _margins(section, role, blocks, scale, page_width):
    story = getattr(section, role)
    story.is_linked_to_previous = False
    rows = []
    for b in sorted(blocks, key=lambda b: _box(b)[1]):
        x, y, r, d = _box(b)
        if not rows or abs(d-_box(rows[-1][0])[3]) > .45*(d-y):
            rows.append([])
        rows[-1].append(b)
    for i, row in enumerate(rows):
        p = story.paragraphs[0] if i == 0 else story.add_paragraph()
        _format(p)
        row.sort(key=lambda b: _box(b)[0])
        x, _, r, _ = _box(row[0])
        center = (x+r)/(2*page_width)
        p.alignment = (WD_ALIGN_PARAGRAPH.LEFT if len(row)>1 else
                       WD_ALIGN_PARAGRAPH.CENTER if .35 <= center <= .65 else
                       WD_ALIGN_PARAGRAPH.RIGHT if center > .65 else WD_ALIGN_PARAGRAPH.LEFT)
        for n, b in enumerate(row):
            if n:
                p.style = "Normal"
                offset = min(_box(b)[2]*scale, section.page_width.pt-section.right_margin.pt)
                stop = Pt(max(1, offset-section.left_margin.pt))
                p.paragraph_format.tab_stops.add_tab_stop(stop, WD_TAB_ALIGNMENT.RIGHT)
            _runs(p, b, scale, "\t" if n else "")


def _floating_picture(p, block, scale, order, paragraph_top):
    """Use a native Word drawing behind text, outside the line-height calculation."""
    if block.get("vector"):
        return shapes.draw(p, block, scale, order, paragraph_top)
    x, y, r, d = _box(block)
    shape = p.add_run().add_picture(block["image_path"], width=Pt((r-x)*scale), height=Pt((d-y)*scale))
    anchor = shape._inline
    anchor.tag = qn("wp:anchor")
    anchor.attrib.update({"distT":"0", "distB":"0", "distL":"0", "distR":"0",
                          "simplePos":"0", "relativeHeight":str(order), "behindDoc":"1",
                          "locked":"0", "layoutInCell":"1", "allowOverlap":"1"})
    origin = OxmlElement("wp:simplePos")
    origin.attrib.update({"x":"0", "y":"0"})
    anchor.insert(0, origin)
    for i, (axis, offset) in enumerate((("H", x), ("V", y)), 1):
        pos = OxmlElement("wp:position"+axis)
        # A label's background must follow its paragraph when edits wrap.
        relative = axis == "V" and "row" in block
        pos.set("relativeFrom", "paragraph" if relative else "page")
        value = OxmlElement("wp:posOffset")
        value.text = str(int(Pt(offset*scale - (paragraph_top if relative else 0))))
        pos.append(value)
        anchor.insert(i, pos)
    anchor.find(qn("wp:extent")).addnext(OxmlElement("wp:wrapNone"))


def _ruled_body(doc, section, page, scale):
    """Editable row paragraphs, with tab stops for fields sharing a baseline."""
    lines = [b for b in page["blocks"] if b["type"] != "image"]
    drawings = page["artwork"] + [b for b in page["blocks"] if b["type"] == "image"]
    left = max(0, min(_box(b)[0] for b in lines)-3)
    section.left_margin, section.right_margin = Pt(left*scale), Pt(6)
    section.bottom_margin = Pt(6)
    section.header_distance = section.footer_distance = Pt(0)
    if len(doc.sections) > 1:
        for side in ("header", "footer"):
            story = getattr(section, side)
            story.is_linked_to_previous = False
            _spacer(story.paragraphs[0])
    previous = None
    end = 0.
    for index, group in groupby(lines, key=lambda b: b["row"]):
        row = list(group)
        size = max(b["style"]["size"] for b in row) * scale
        baseline = median(b["baseline"] for b in row)*scale
        # Word's exact line box places the baseline about 80% down the line.
        # Limit leading to the space available on tightly set pages.
        height = _clamp((baseline-end)/.8, 1.1*size, 1.4*size)
        top = baseline - .8*height
        if previous is None:
            section.top_margin = Pt(max(0, top))
            end = section.top_margin.pt
        else:
            # Store the gap on the preceding row so the anchor origin is
            # unambiguous in both Writer and Word.
            previous.space_after = Pt(max(0, top-end))
            end += previous.space_after.pt
        p = doc.add_paragraph(style=_paragraph_style(row[0]) if row[0]["type"]=="heading" else "Normal")
        for prop in ("autoSpaceDE", "autoSpaceDN", "snapToGrid"):
            _field(p._p.get_or_add_pPr(), prop, val="0")
        fmt = _format(p)
        fmt.line_spacing = Pt(height)
        fmt.left_indent = Pt((_box(row[0])[0]-left)*scale)
        for order, drawing in enumerate(drawings):
            if drawing.get("row", 0) == index:
                _floating_picture(p, drawing, scale, order, end)
        for j, b in enumerate(row):
            if j:
                fmt.tab_stops.add_tab_stop(Pt((_box(b)[0]-left)*scale))
                p.add_run().add_tab()
            _runs(p, b, scale, tab_origin=left)
        end += fmt.line_spacing.pt
        previous = fmt


def _frame_groups(blocks, width):
    """Keep regular lines of a paragraph together, even in a positioned page."""
    for group in _paragraph_groups(blocks, width):
        if len(group) == 1:
            yield group
            continue
        # Irregular labels, manual corrections and OCR need independent anchors.
        if (len(group) <= 24 and all(b.get("source") == "pdf" and not b.get("edited")
                                    and b.get("baseline") is not None for b in group)):
            steps = [b["baseline"]-a["baseline"] for a,b in zip(group,group[1:])]
            starts = [_box(b)[0] for b in group[1:]]
            size = group[0]["style"]["size"]
            if (max(starts)-min(starts) < 1.5 and max(steps)-min(steps) < 1
                    and size*1.05 <= min(steps) and max(steps) <= size*1.8
                    and max(abs(b["style"]["size"]-size) for b in group) <= .25
                    and min(_box(b)[2]-_box(b)[0] for b in group[:-1]) >= 9*size):
                yield group
                continue
        for line in group:
            yield [line]


def _positioned(doc,section,page,scale):
    """Anchored editable paragraphs. Leave a normal paragraph for section breaks."""
    section.left_margin=section.right_margin=Pt(0)
    section.top_margin=section.bottom_margin=Pt(0)
    section.header_distance=section.footer_distance=Pt(0)
    for side in ('header','footer'):
        story=getattr(section,side)
        story.is_linked_to_previous=False
        _spacer(story.paragraphs[0])
    base=doc.add_paragraph()
    _spacer(base)
    w,_=_dimensions(page)
    # Keep real tables in the normal Word story. Allocate their original
    # gaps with exact spacers, independent of the surrounding text frames.
    bottom=1./scale
    first_table=True
    groups = ([b] for b in page["blocks"]) if page.get("separate_frames") else _frame_groups(page["blocks"],w)
    for order,group in enumerate(groups):
        b=group[0]
        if b["type"]=="table":
            x,y,r,d=_box(b)
            spacer=base if first_table else _spacer(doc.add_paragraph())
            first_table=False
            spacer.paragraph_format.line_spacing=Pt(max(1,(y-bottom)*scale))
            _table(doc,b,(r-x)*scale,scale,positioned=True)
            bottom=d
            continue
        if b['type']=='image':
            _floating_picture(base,b,scale,order,0)
            continue
        x,y,r,d=_box(b)
        size=b["style"]["size"]*scale
        p=doc.add_paragraph(style=_paragraph_style(b))
        props=p._p.get_or_add_pPr()
        height=max(2.,size*1.18)
        top=max(0,b["baseline"]*scale-.91*size)
        if len(group)>1:
            height=(group[-1]["baseline"]-b["baseline"])*scale/(len(group)-1)
            top=max(0,b["baseline"]*scale-.8*height+.034*size)
            x=min(_box(line)[0] for line in group)
            r=max(_box(line)[2] for line in group)
        # Allow for substituted fonts. A wrap here would overlap the
        # next page-relative paragraph.
        width=min(w-x,(r-x)*1.22+8)
        if b.get("math"):
            width=min(w-x,(r-x)*1.5+12)
            if b.get("math_image"):
                top=y*scale
        _field(props,"framePr",wrap="none",vAnchor="page",hAnchor="page",
               x=round(x*scale*20),y=round(top*20),w=max(20,round(width*scale*20)),
               hSpace=0,vSpace=0,hRule="auto")
        for prop in ("autoSpaceDE","autoSpaceDN","snapToGrid"):
            _field(props,prop,val=0)
        fmt=_format(p)
        margin=(_box(group[-1])[0]-x)*scale
        fmt.left_indent=Pt(margin)
        fmt.first_line_indent=Pt((_box(b)[0]-x)*scale-margin)
        if not b.get("math"):
            fmt.line_spacing=Pt(height)
        for idx,line in enumerate(group):
            if idx:
                p.add_run().add_break()
            _runs(p,line,scale,tab_origin=x,fit=True)
    _spacer(doc.add_paragraph())


def write_docx(pages: list[dict], target: Path) -> None:
    """Create a Word document using semantic paragraphs, real grids and sections."""
    typography.rank_headings(b for page in pages for b in page["blocks"])
    doc = Document()
    doc.core_properties.author = "ScanStar"
    doc.core_properties.title = Path(target).stem
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    _field(style.element.get_or_add_rPr(), "rFonts", eastAsia="宋体")
    repeats = Counter(key for page in pages for key in {
        _margin_key(page, b) for b in page["blocks"]} if key is not None)
    for n, page in enumerate(pages):
        section = doc.sections[0] if n == 0 else doc.add_section(WD_SECTION_START.NEW_PAGE)
        if n:
            _spacer(doc.paragraphs[-1])
        w, h = _dimensions(page)
        scale = 595/min(w, h) if page.get("photo") else 1.
        scale = min(scale, 1500/max(w, h))
        pw, ph = max(144., w*scale), max(144., h*scale)
        section.orientation = WD_ORIENT.LANDSCAPE if pw > ph else WD_ORIENT.PORTRAIT
        section.page_width, section.page_height = Pt(pw), Pt(ph)
        section.header_distance = section.footer_distance = Pt(10)
        _field(section._sectPr, "cols", num=1, equalWidth=1)
        if page.get("positioned"):
            _positioned(doc,section,page,scale)
            continue
        if page.get("artwork"):
            _ruled_body(doc, section, page, scale)
            continue
        groups = {"header": [], "footer": [], "body": []}
        for b in page["blocks"]:
            key = _margin_key(page, b)
            role = b["type"] if b["type"] in {"header", "footer"} else (
                key[0] if key and repeats[key] > 1 else "body")
            groups[role].append(b)
        if groups["header"]:
            section.header_distance = Pt(_clamp(min(_box(b)[1] for b in groups["header"])*scale, 5, ph*.065))
        if groups["footer"]:
            section.footer_distance = Pt(_clamp((h-max(_box(b)[3] for b in groups["footer"]))*scale, 5, ph*.052))
        body = groups["body"]
        if body:
            boxes = [_box(b) for b in body]
            x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
            r = max(b[2] for b in boxes)
            left = _clamp(x*scale-3, 6, pw*.14)
            right = _clamp((w-r)*scale-10, 6, min(pw*.14, left))
            top = _clamp(y*scale-2, 30 if groups["header"] else 6, min(ph*.2, 100))
        else:
            left = right = top = 24.
        bottom = 28 if groups["footer"] else 10
        section.left_margin, section.right_margin = Pt(left), Pt(right)
        section.top_margin, section.bottom_margin = Pt(top), Pt(bottom)
        for side in ("header", "footer"):
            _margins(section, side, groups[side], scale, w)
        layers = page.get("shapes")
        if layers:
            start = len(doc.paragraphs)
        _body(doc, body, scale, left/scale, pw-left-right, ph-top-bottom, top/scale)
        if layers:
            paragraphs = doc.paragraphs
            anchor = paragraphs[start] if start < len(paragraphs) else _spacer(doc.add_paragraph())
            for order, layer in enumerate(layers):
                _floating_picture(anchor, layer, scale, order, 0)
    doc.save(str(target))
