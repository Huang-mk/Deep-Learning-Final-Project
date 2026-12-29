"""Extract a common, editable page model from born-digital and scanned sources.

Public boxes always use the displayed source page (top left origin).  A rotated
scan also keeps an upright reading box for ordering and Word layout.  No OCR is
run on plain text pages, and we never put a whole-page scan behind its text.
"""
from __future__ import annotations

import ctypes
import re
import unicodedata
from collections import Counter
from pathlib import Path
from statistics import median
from uuid import uuid4

import cv2
import numpy as np
import pdfplumber
import pypdfium2 as pdfium
from lxml import html
from PIL import Image

from . import shapes, typography

_LIST = re.compile(r"^(?:[•●◦▪◆▶·]|[-–—]\s|\d{1,3}[、.)．]|[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十]+、)")
_PAGE_NUMBER = re.compile(r"^[\s―—-]*(?:(?:第|page)\s*)?\d{1,5}(?:\s*(?:of|[/／共])\s*\d+)?\s*页?[\s―—-]*$", re.I)
_INVALID = re.compile(r"\(cid:\d+\)|[\x00-\x08\x0b\x0c\x0e-\x1f\ue000-\uf8ff\ufffd\ufffe\uffff]")
_LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"})


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _covered(a, b):
    return _overlap(a, b) / max(.01, _area(a))


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _clip(b, w, h):
    return [max(0., float(b[0])), max(0., float(b[1])), min(w, float(b[2])), min(h, float(b[3]))]


def _upright(b, rotation, w, h):
    x, y, r, d = b
    return {90: [y, w-r, d, w-x], 180: [w-r, h-d, w-x, h-y],
            270: [h-d, x, h-y, r]}.get(rotation, list(b))


def _new_page(w, h):
    return {"width": float(w), "height": float(h), "blocks": [], "warnings": []}


def _image_block(work, image, box, rotation=0):
    # Keep only the local figure. The page model can be re-exported after edits.
    work.mkdir(parents=True, exist_ok=True)
    path = work / f"figure-{uuid4().hex}.png"
    if rotation:
        image = image.rotate(rotation, expand=True)
    image.save(path, "PNG")
    return {"type": "image", "bbox": list(box), "text": "", "confidence": 1.,
            "aspect": image.width / image.height,
            "image_path": str(path.resolve())}


def _color(value):
    if value is None:
        return "000000"
    v = value if isinstance(value, (list, tuple)) else [value]
    if not all(isinstance(x, (int, float)) for x in v):
        return "000000"
    if len(v) == 1:
        v = v * 3
    if len(v) == 4:
        v = [(1 - k) * (1 - v[3]) for k in v[:3]]
    if len(v) != 3:
        return "000000"
    return "".join(f"{max(0, min(255, round(255*x))):02X}" for x in v)


def _font(c):
    name = str(c.get("fontname", "")).split("+")[-1]
    return {"font": name, "size": round(float(c["size"]), 1),
            "bold": bool(c.get("stroked") or re.search(r"bold|heavy|black|demi|cmbx\d|nimbusrom.*-medi|粗体", name, re.I)),
            "italic": bool(re.search(r"ital|oblique|cm(?:ti|sl|mi)\d|斜体", name, re.I)),
            "color": _color(c.get("non_stroking_color"))}


def _text_line(chars, positioned=False):
    while chars and not chars[-1]["text"].strip():
        chars.pop()
    if not chars:
        return None
    styles = [_font(c) for c in chars]
    main = dict(Counter(tuple(s.items()) for s in styles).most_common(1)[0][0])
    baseline = median(c["bbox"][3] + c["y0"] - c["matrix"][5]
                      for c,s in zip(chars, styles) if s["size"] == main["size"])
    runs = []
    last = None
    for i, (c, style) in enumerate(zip(chars, styles)):
        text = c["text"].translate(_LIGATURES)
        if .45*main["size"] <= style["size"] <= .88*main["size"] and text.strip():
            # Inline exponents and subscripts often use a smaller face and a
            # translated text matrix. Retain the actual size and baseline.
            rise = baseline - (c["bbox"][3] + c["y0"] - c["matrix"][5])
            if abs(rise) < .05*main["size"]:
                rise = baseline - (c["bbox"][3] - .22*c["size"])
            if .14*main["size"] < abs(rise) < .8*main["size"]:
                style["rise"] = round(rise, 2)
        if last and not (text[:1].isspace() or last["text"][-1:].isspace()):
            gap = c["bbox"][0] - last["bbox"][2]
            unit = min(c["size"], last["size"])
            if gap > .18 * unit and text[:1].isascii() and last["text"][-1:].isascii():
                text = " " + text
            elif gap > .42 * unit and re.match(r"[\u3400-\u9fff]{2}", last["text"][-1:] + text[:1]):
                text = " " + text
            if positioned and text.startswith(" "):
                # A geometric word gap is now a real Word space. Do not
                # expand the preceding run by the same amount a second time.
                runs[-1]["extra"] -= gap
        space = text.isspace()
        if (runs and style == runs[-1]["style"]
                and (not positioned or space == runs[-1]["text"].isspace())):
            runs[-1]["text"] += text
        else:
            runs.append({"text": text, "style": style})
        if positioned:
            # Recover tracking and expanded spaces from the original advances.
            # Wide runs of spaces (including the gap after a bullet) are tabs.
            run = runs[-1]
            end = chars[i+1]["bbox"][0] if i+1 < len(chars) else c["bbox"][2]
            start = last["bbox"][2] if last and text.startswith(" ") and text != c["text"] else c["bbox"][0]
            run.setdefault("x", start)
            run["extent"]=c["bbox"][2]-run["x"]
            run["extra"] = run.get("extra", 0.) + end - c["bbox"][2]
            if space and end - run["x"] >= c["size"] * .7:
                run["tab_to"] = end
        last = c
    line = {"type": "text", "bbox": _union([c["bbox"] for c in chars]),
            "text": "".join(r["text"] for r in runs), "runs": runs,
            "style": main, "confidence": 1., "source": "pdf"}
    tags = {c.get("tag") for c in chars if c["text"].strip()}
    if len(tags) == 1:
        tag = str(tags.pop())
        if re.fullmatch("H[1-6]", tag):
            line["tag_level"] = int(tag[1])
    if positioned:
        # Convert the PDF text matrix origin to the same top-down crop
        # coordinates as the glyph boxes. Different fonts have different descents.
        line["baseline"] = baseline
    return line


def _native_lines(glyphs, positioned=False, tight=False):
    """Use glyph geometry, not PDF stream order, to form lines and runs."""
    rows = []
    for c in sorted(glyphs, key=lambda g: g["bbox"][1]):
        _, y, _, bottom = c["bbox"]
        center = (y + bottom) / 2
        for row in reversed(rows[-4:]):
            taller = max(row[1], bottom-y)
            shorter = min(row[1], bottom-y)
            if (abs(center-row[0]) < .40 * taller or
                    (.45*taller <= shorter <= .88*taller and abs(center-row[0]) < .52*taller)):
                row[2].append(c)
                if bottom-y > 1.25*row[1]:
                    row[0], row[1] = center, bottom-y
                break
        else:
            rows.append([center, bottom-y, [c]])
    result = []
    for _, height, raw in rows:
        group = []
        end = None
        for c in sorted(raw, key=lambda g: g["bbox"][0]):
            # Preserve explicit spaces in a running header. A geometric gap
            # between otherwise unrelated text runs still separates columns.
            # A leading space can belong to a distant second column. Test
            # the gap before that space, not just the gap after it.
            threshold=max(5.,.78*height) if tight else max(9.,1.12*height)
            if end is not None and c["bbox"][0] - end > threshold:
                line = _text_line(group, positioned)
                if line:
                    result.append(line)
                group = []
                end = None
            if not c["text"].strip() and not group:
                continue
            group.append(c)
            end = c["bbox"][2]
        line = _text_line(group, positioned)
        if line:
            result.append(line)
    return result


def _unique(values, tolerance=1.5):
    result = []
    for v in sorted(values):
        if not result or v - result[-1] > tolerance:
            result.append(v)
    return result


def _table(box, rows, merges, confidence, widths=None):
    # TSV is the editable public representation. Merges refer to this same
    # rectangular grid, including the empty placeholders under spanned cells.
    text = "\n".join("\t".join(str(v).replace("\t", " ").replace("\n", " ").strip() for v in row) for row in rows)
    return {"type": "table", "bbox": list(box), "text": text, "merges": merges,
            "widths": widths or [], "confidence": confidence}


def _html_table(box, markup, confidence):
    """Read PP-Structure's grid, accounting for rowspan/colspan in both axes."""
    if not markup or len(markup) > 2_000_000:
        return None
    try:
        trs = html.fromstring(markup).xpath("descendant-or-self::tr")
        if not 1 <= len(trs) <= 500:
            return None
        cells, merges = {}, []
        for i, tr in enumerate(trs):
            j = 0
            for cell in tr.xpath("./td|./th"):
                while (i, j) in cells:
                    j += 1
                nr, nc = int(cell.get("rowspan", "1")), int(cell.get("colspan", "1"))
                if min(nr, nc) < 1 or i + nr > len(trs) or j + nc > 60:
                    return None
                for r in range(i, i + nr):
                    for k in range(j, j + nc):
                        if (r, k) in cells:
                            return None
                        cells[r, k] = ""
                cells[i, j] = cell.text_content().strip()
                if nr*nc > 1:
                    merges.append([i, j, i+nr-1, j+nc-1])
                j += nc
        if not any(cells.values()):
            return None
        cols = 1 + max(j for i, j in cells)
        if len(cells) != cols * len(trs):
            return None
        return _table(box, [[cells[i, j] for j in range(cols)] for i in range(len(trs))], merges, confidence)
    except (ValueError, TypeError, OverflowError, html.etree.ParserError):
        return None


def _grid_table(boxes, items, native, ink=None):
    """Map ruling-derived rectangles to editable cells, including merged cells."""
    xs = _unique([x for b in boxes for x in (b[0], b[2])])
    ys = _unique([y for b in boxes for y in (b[1], b[3])])
    rows, cols = len(ys)-1, len(xs)-1
    if rows < 2 or cols < 2 or rows > 500 or cols > 60 or rows*cols > 8000:
        return None
    origin, limits = {}, {}
    merges = []
    for x, y, r, d in boxes:
        i, ei = [min(range(rows+1), key=lambda k: abs(ys[k]-v)) for v in (y, d)]
        j, ej = [min(range(cols+1), key=lambda k: abs(xs[k]-v)) for v in (x, r)]
        if i >= ei or j >= ej:
            return None
        limits[i,j] = (xs[j], ys[i], xs[ej], ys[ei])
        for a in range(i, ei):
            for b in range(j, ej):
                if (a, b) in origin:
                    return None
                origin[a, b] = (i, j)
        if ei > i+1 or ej > j+1:
            merges.append([i, j, ei-1, ej-1])
    if len(origin) != rows * cols:
        return None
    groups = {}
    from bisect import bisect_right
    for item in items:
        x, y, r, d = item["bbox"]
        pos = (bisect_right(ys, (y+d)/2)-1, bisect_right(xs, (x+r)/2)-1)
        if pos in origin:
            groups.setdefault(origin[pos], []).append(item)
    if not groups:
        return None
    # Some scientific tables have a header rule and vertical separators
    # but no body rules. Split the tall cells only when all columns agree
    # and a compact key/value column confirms these are records.
    if native and ink and rows == 2 and not merges:
        columns = [_native_lines(groups.get((1,j), [])) for j in range(cols)]
        n = len(columns[0])
        if (3 <= n <= 499 and (n+1)*cols <= 8000 and all(len(col)==n for col in columns)
                and any(all(len(line["text"]) <= 8 for line in col) for col in columns)):
            bands = [_union([line["bbox"] for line in row]) for row in zip(*columns)]
            if all(a[3] <= b[1]+1 for a,b in zip(bands,bands[1:])):
                cuts = ys[:2] + [(a[3]+b[1])/2 for a,b in zip(bands,bands[1:])] + ys[-1:]
                if all(b-a > 3 for a,b in zip(cuts,cuts[1:])):
                    cells = [(x,y,r,d) for y,d in zip(cuts,cuts[1:]) for x,r in zip(xs,xs[1:])]
                    return _grid_table(cells, items, True, ink)
    texts = [[""] * cols for _ in range(rows)]
    styles = {f"{i},{j}": ink.cell(box) for (i, j), box in limits.items()} if ink else {}
    for (i, j), group in groups.items():
        lines = _native_lines(group) if native else sorted(group, key=lambda z: (z["bbox"][1], z["bbox"][0]))
        texts[i][j] = " ".join(line["text"] for line in lines)
        if not native:
            # Chinese typesetting can wrap mid-word. Do not add a space there.
            texts[i][j] = re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", texts[i][j])
        if lines and native:
            x, y, r, d = _union([line["bbox"] for line in lines])
            a, b, c, e = limits[i,j]
            left, right = x-a, c-r
            align = "center" if abs(left-right) < .12*(c-a) else "left" if left < right else "right"
            style = styles.setdefault(f"{i},{j}", {})
            style.update(lines[0]["style"], align=align, padding=max(0, min(left, right)))
            if abs((y-b)-(e-d)) > max(6, .2*(e-b)):
                style["vertical"] = "top" if y-b < e-d else "bottom"
            # TSV edits must keep their row/column boundaries. Store the actual
            # line breaks and rich text separately, including inline font changes.
            if len(lines) > 1 or len(lines[0]["runs"]) > 1:
                runs = []
                for n, line in enumerate(lines):
                    if n:
                        sep = "\n" if line["bbox"][1] >= lines[n-1]["bbox"][3]-1 else " "
                        runs[-1]["text"] += sep
                    runs.extend(line["runs"])
                style["runs"] = runs
    confidence = min((item.get("confidence", 1.) for group in groups.values() for item in group), default=1.)
    t = _table(_union(boxes), texts, merges, confidence, [round(b-a, 2) for a, b in zip(xs, xs[1:])])
    if native:
        t["style"] = {"size": median(c["size"] for g in groups.values() for c in g)}
        t["cell_styles"] = styles
        t["row_heights"] = [round(b-a, 2) for a, b in zip(ys, ys[1:])]
    return t


def _borderless(lines, *, ink=None, glyphs=None):
    """Accept repeated aligned fields only, not ordinary two-column prose."""
    rows = []
    for line in sorted(lines, key=lambda b: b["bbox"][1]):
        x, y, r, d = line["bbox"]
        if not rows or abs(rows[-1][0]["bbox"][1] - y) > .55*(d-y):
            rows.append([])
        rows[-1].append(line)
    tables, run = [], []

    def flush():
        minimum = 2 if ink else 3
        if not minimum <= len(run) <= 500 or len(run)*len(run[0]) > 8000:
            return
        cols = len(run[0])
        if cols == 2 and not all(len(row[0]["text"]) <= 16 and len(row[1]["text"]) <= 32 for row in run):
            return
        if ink:
            cells = ink.horizontal_grid(run)
            if cells:
                table = _grid_table(cells, glyphs, True, ink)
                if table:
                    tables.append(table)
            return
        if cols == 2 and not all(re.fullmatch(r"[\d\s,./:%+¥￥$-]+", row[1]["text"].strip()) for row in run[1:]):
            return
        boxes = [l["bbox"] for row in run for l in row]
        confidence = min(l["confidence"] for row in run for l in row)
        table = _table(_union(boxes), [[l["text"] for l in row] for row in run], [], confidence)
        table["borderless"] = True
        sizes = [l["style"]["size"] for row in run for l in row if l.get("style", {}).get("size")]
        if sizes:
            table["style"] = {"size": median(sizes)}
        if all(l.get("source")=="pdf" for row in run for l in row):
            # In a grid without rules the column starts are the leftmost
            # characters in each field. Do not invent equal-width columns.
            xs=[min(row[j]["bbox"][0] for row in run) for j in range(cols)]+[table["bbox"][2]]
            ys=[min(l["bbox"][1] for l in row) for row in run]+[table["bbox"][3]]
            if all(b-a>3 for edges in (xs,ys) for a,b in zip(edges,edges[1:])):
                styles = {}
                for j in range(cols):
                    fields = [row[j] for row in run]
                    starts = [line["bbox"][0] for line in fields]
                    ends = [line["bbox"][2] for line in fields]
                    right = max(ends)-min(ends)+1 < max(starts)-min(starts)
                    for i, line in enumerate(fields):
                        pad = xs[j+1]-ends[i] if right else starts[i]-xs[j]
                        style = dict(line["style"], align="right" if right else "left",
                                     padding=max(0, pad), vertical="top")
                        if len(line.get("runs", [])) > 1:
                            style["runs"] = line["runs"]
                        styles[f"{i},{j}"] = style
                table["positioned_grid"]={
                    "widths":[b-a for a,b in zip(xs,xs[1:])],
                    "row_heights":[b-a for a,b in zip(ys,ys[1:])],
                    "cell_styles":styles}
        tables.append(table)

    def aligned(first, other, height):
        x, _, r, _ = first["bbox"]
        a, _, c, _ = other["bbox"]
        if abs(x-a) <= max(5, height):
            return True
        return first.get("source") == "pdf" and (abs(r-c) <= 3 or abs(x+r-a-c) <= 6)

    for row in rows:
        row.sort(key=lambda l: l["bbox"][0])
        if run:
            h = row[0]["bbox"][3] - row[0]["bbox"][1]
            if (len(row) != len(run[0]) or row[0]["bbox"][1]-run[-1][0]["bbox"][3] > h*2.5
                    or not all(aligned(l, m, h) for l, m in zip(run[0], row))):
                flush()
                run = []
        if 2 <= len(row) <= 30:
            run.append(row)
    flush()
    return tables


def _table_preserves_text(table, lines):
    # Table markup can have the right length but contain only repeated junk.
    # Compare character counts independently of the cell reading order.
    source = "".join("".join(line["text"].split()) for line in lines)
    result = "".join(table["text"].split())
    if len(result) < .85 * len(source):
        return False
    expected = Counter(c for c in source.casefold() if c.isalnum())
    if sum(expected.values()) < 12:
        return True
    shared = expected & Counter(result.casefold())
    return sum(shared.values()) >= .7 * sum(expected.values())


def _photo_grid(image, lines):
    """Recover a dominant ruled form even when its dividers bow after dewarping."""
    w, h = image.size
    if min(w, h) < 320 or len(lines) < 6:
        return None
    scale = min(1., 1200 / max(w, h))
    gray = cv2.resize(np.asarray(image.convert("L")), None, fx=scale, fy=scale,
                      interpolation=cv2.INTER_AREA)
    mask = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                 cv2.THRESH_BINARY_INV, 21, 14)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)

    def dividers(grid):
        # Measure only connected ink. Permit small lateral shifts along each
        # ruling, but require support across nearly the entire opposite axis.
        length, width = grid.shape
        counts = grid.sum(axis=0)
        peaks = np.flatnonzero(counts >= .035 * length)
        margin = max(3, round(width*.08))
        if any(edge.any(axis=1).mean() < .8 for edge in (grid[:,:margin], grid[:,-margin:])):
            return []
        cuts = [0]
        for group in np.split(peaks, np.flatnonzero(np.diff(peaks) > 7) + 1):
            if not group.size or group[0] < .08*width or group[-1] > .92*width:
                continue
            if group[-1]-group[0] > .05*width:
                return []
            stripe = grid[:,group[0]-2:group[-1]+3]
            if stripe.any(axis=1).mean() < .80:
                return []  # partial rule, possibly a merged cell
            cuts.append(round(np.average(group, weights=counts[group])))
        return cuts + [width]

    for label, (x, y, cw, ch, area) in enumerate(stats[1:], 1):
        if int(cw)*int(ch) < .40*gray.size or not .003 < area/(cw*ch) < .10:
            continue
        grid = labels[y:y+ch, x:x+cw] == label
        xs, ys = dividers(grid), dividers(grid.T)
        if not (3 <= len(xs) <= 30 and 3 <= len(ys) <= 100):
            continue
        xs = [min(w, round((x+v)/scale)) for v in xs]
        ys = [min(h, round((y+v)/scale)) for v in ys]
        # This shortcut replaces semantic parsing only for a full-page table.
        # A caption or a line crossing a divider needs the normal layout pass.
        if any(not (xs[0] < (l+r)/2 < xs[-1] and ys[0] < (t+b)/2 < ys[-1])
               or any(l+.2*(r-l) < cut < r-.2*(r-l) for cut in xs[1:-1])
               for l,t,r,b in (line["bbox"] for line in lines)):
            continue
        cells = [(l,t,r,b) for t,b in zip(ys,ys[1:]) for l,r in zip(xs,xs[1:])]
        return _grid_table(cells, lines, native=False)
    return None


def _scan_grids(image, lines):
    """Connected ruling lines provide a CPU fallback for scanned tables."""
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    if min(h, w) < 80:
        return []
    mask = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 17, 10)
    horiz = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, max(25, w//28)), np.uint8))
    vert = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((max(25, h//45), 1), np.uint8))
    grid = cv2.dilate(horiz | vert, np.ones((3, 3), np.uint8))
    contours, hierarchy = cv2.findContours(grid, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None or len(contours) > 8000:
        return []
    regions = {}
    # OpenCV 4 returns (1, N, 4), while OpenCV 5 returns (N, 4).
    for contour, info in zip(contours, hierarchy.reshape(-1, 4)):
        if info[3] < 0:
            continue
        x, y, cw, ch = cv2.boundingRect(contour)
        if cw < 16 or ch < 9 or cv2.contourArea(contour) < .78*cw*ch:
            continue
        regions.setdefault(info[3], []).append((x, y, x+cw, y+ch))
    tables = []
    for cells in regions.values():
        if len(cells) < 3:
            continue
        xs = _unique([x for b in cells for x in (b[0], b[2])], max(6, w*.004))
        ys = _unique([y for b in cells for y in (b[1], b[3])], max(6, h*.003))
        if len(xs) > 61 or len(ys) > 501:
            continue
        snap = [[min(vals, key=lambda v: abs(v-c)) for vals, c in zip((xs, ys, xs, ys), cell)] for cell in cells]
        t = _grid_table(snap, lines, native=False)
        if t:
            tables.append(t)
    return tables


def _duplicate(box, text, native):
    """Allow one OCR line to correspond to several native runs and vice versa."""
    similar = [n for n in native if _overlap(box, n["bbox"]) > .38 * min(_area(box), _area(n["bbox"]))]
    if not similar:
        return False
    norm = lambda s: "".join(unicodedata.normalize("NFKC", s).lower().split())
    a = norm(text)
    return any(_covered(box, n["bbox"]) > .46 or a in norm(n["text"])
               or (len(norm(n["text"])) > 2 and norm(n["text"]) in a) for n in similar)


def _verified_text_layer(src, index, image, size, glyphs, lines):
    """Trust only simple, clean scans with corroborated invisible text."""
    if not (160 <= len(glyphs) <= 12000 and 6 <= len(lines) <= 180):
        return False
    # Avoid tables, formulas, uncertain character mappings and split columns.
    previous = 0
    samples = []
    def normalize(s):
        return "".join(unicodedata.normalize("NFKC", s).split())
    for line in lines:
        x,y,r,b = line["bbox"]
        text = normalize(line["text"])
        if (line["type"] != "text" or y < previous - .15*(b-y)
                or _INVALID.search(text) or re.search(r"(.)\1{6}", text)):
            return False
        previous = b
        if len(text) >= 16 and r-x > size[0]*.35:
            samples.append(line)
    if len(samples) < 3:
        return False
    try:
        with pdfium.PdfDocument(src) as pdf:
            page = pdf[index]
            raw = pdfium.raw
            modes = {raw.FPDFTextObj_GetTextRenderMode(obj)
                     for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT])}
            if modes != {3}:  # PDF text rendering mode 3 is invisible.
                return False
        sx, sy = image.width/size[0], image.height/size[1]
        def pixels(box):
            x,y,r,b = box
            return round(x*sx),round(y*sy),round(r*sx),round(b*sy)
        # Every glyph needs visible ink and every non-white pixel must be
        # accounted for, including small colored stamps and table borders.
        rgb = np.asarray(image)
        ink = rgb.min(axis=2) < 245
        unexplained = ink.copy()
        for char in glyphs:
            if not char["text"].strip():
                continue
            x,y,r,b = pixels(char["bbox"])
            if (b-y < 10 or not ink[y:b,x:r].any()
                    or ink[y:b,x:r].mean() > .85):
                return False
            pad = round(.16*(b-y))
            unexplained[max(0,y-pad):b+pad, max(0,x-pad):r+pad] = False
        if unexplained.any():
            return False
        from .vision import lite
        # Recognize thin line crops, never send native text to the recognizer.
        for line in (samples[0],samples[len(samples)//2],samples[-1]):
            x,y,r,b = pixels(line["bbox"])
            pad = max(2,round(.12*(b-y)))
            region = rgb[max(0,y-pad):b+pad,max(0,x-pad):r+pad]
            match = lite()(cv2.cvtColor(region,cv2.COLOR_RGB2BGR),
                           use_det=False,use_cls=False,use_rec=True)
            if (not match.txts or match.scores[0] < .93
                    or normalize(match.txts[0]) != normalize(line["text"])):
                return False
    except Exception:
        # An unavailable lightweight verifier must never skip the normal pass.
        return False
    return True


def _scan_region(image, bbox, work, ocr, structure, page, native=(), whole=False):
    """Return supplementary lines and figures in page coordinates."""
    w, h = image.size
    sx, sy = (bbox[2]-bbox[0])/w, (bbox[3]-bbox[1])/h

    def to_page(b):
        return [round(bbox[0] + b[0]*sx, 3), round(bbox[1] + b[1]*sy, 3),
                round(bbox[0] + b[2]*sx, 3), round(bbox[1] + b[3]*sy, 3)]

    raw = ocr(image)
    angle = int(raw[0].get("rotation", 0)) % 360 if raw else 0
    lines = []
    for line in raw:
        b = _clip(line["bbox"], w, h)
        text = line["text"].strip()
        if not text or not _area(b):
            continue
        lines.append({"bbox": b, "type": "text", "source": "ocr", "text": text,
                      "confidence": float(line["confidence"]), "candidates": line.get("candidates", [])})
    if whole:
        page["rotation"] = angle
    if not lines:
        if native or image.convert("L").getextrema()[0] >= 250:
            return []
        page["warnings"].append("此区域未找到可编辑文字，已保留原图。")
        return [_image_block(work, image, bbox, angle)]

    # A photograph or logo with incidental lettering should stay in the DOCX.
    if not whole and len(lines) <= 3 and sum(_area(l["bbox"]) for l in lines) < w*h*.16:
        thumb = np.asarray(image.convert("L").resize((96, 96)))
        if (np.mean(thumb < 210) > .38 or sum(len(l["text"]) for l in lines) < 3) and not native:
            # Orientation predictions on a cropped figure apply only to its
            # incidental labels. Turning the figure distorts its aspect ratio.
            return [_image_block(work, image, bbox)]

    original = image
    if angle:
        image = image.rotate(angle, expand=True)
        for l in lines:
            l["bbox"] = _upright(l["bbox"], angle, w, h)
    iw, ih = image.size
    parts = []
    form = _photo_grid(image, lines) if page.get("photo") and whole else None
    if form:
        review = [line["text"] for line in lines if line["confidence"] < .90]
        if review:
            samples = "、".join("“"+text[:18]+"”" for text in review[:3])
            page["warnings"].append(f"表格中有 {len(review)} 行需核对，包括{samples}。")
    grids = [form] if form else _scan_grids(image, lines)
    # Reserve semantic parsing for complex scans. A full text page needs no
    # extra model pass unless text arrives in multiple columns or around figures.
    complex_layout = grids or len(lines) >= 8 or any(
        abs(a["bbox"][1]-b["bbox"][1]) < 8 and a["bbox"][2] < b["bbox"][0] - iw*.08
        for a, b in zip(lines, lines[1:]))
    # The OCR and layout callbacks share the same deskewed input. Both return
    # boxes in source coordinates; rotate each set exactly once for the grid.
    regions = structure(original) if structure and complex_layout and not form else []
    for region in regions:
        kind = region.get("type", "").lower()
        b = _clip(_upright(region["bbox"], angle, w, h), iw, ih)
        if not _area(b):
            continue
        found = [l for l in lines if _covered(l["bbox"], b) > .55]
        if kind == "table":
            t = _html_table(b, region.get("html"), min((l["confidence"] for l in found), default=.8))
            if t and _table_preserves_text(t, found):
                parts.append(t)
                grids = [g for g in grids if _covered(g["bbox"], b) < .5]
                continue
            if any(_covered(g["bbox"], b) > .5 for g in grids):
                continue
            if found:
                page["warnings"].append("表格行列无法可靠还原，已保留识别出的文字行，请核对阅读顺序。")
                continue
        elif kind in {"title", "doc_title", "paragraph_title", "header", "footer", "number", "list"}:
            for l in found:
                l["type"] = {"header": "header", "footer": "footer", "number": "footer",
                             "list": "list"}.get(kind, "heading")
            continue
        elif kind not in {"formula", "inline_formula", "display_formula", "image", "chart", "figure"}:
            continue
        if _area(b) > .90*iw*ih or min(b[2]-b[0], b[3]-b[1]) < 2:
            continue
        if kind in {"image","figure"} and len(found)>=3:
            prose=[line for line in found if line["confidence"]>=.78 and len(line["text"].strip())>=10]
            if len(prose)>=3 and sum(len(line["text"]) for line in prose)>=75:
                # A layout detector can label an illustrated article as a
                # single picture. Keep the text editable and retain a distinct
                # photo when a substantial area lies outside the text envelope.
                x,y,r,d=b
                left,top,right,bottom=_union([line["bbox"] for line in found])
                candidates=([x,y,r,top],[x,bottom,r,d],[x,y,left,d],[right,y,r,d])
                for part in candidates:
                    if _area(part)<.12*_area(b) or min(part[2]-part[0],part[3]-part[1])<32:
                        continue
                    if any(_overlap(part,f["bbox"])>.45*_area(f["bbox"]) for f in lines):
                        continue
                    crop=image.crop(part)
                    thumb=np.asarray(crop.convert("L").resize((96,96)))
                    if thumb.std()>18 and (thumb<211).mean()>.15:
                        parts.append(_image_block(work,crop,part))
                        break
                page["warnings"].append("图文区域内检测到连续正文，已优先保留可编辑文字，请核对插图边界。")
                continue
        parts.append(_image_block(work, image.crop(b), b))
        if kind not in {"image", "figure"}:
            page["warnings"].append("部分复杂表格、图表或公式已按原图保留。")
    parts.extend(grids)
    remaining = [l for l in lines if not any(_covered(l["bbox"], p["bbox"]) > .6 for p in parts)]
    if whole and not remaining and not any(p["type"] == "table" for p in parts) and len(lines) >= 3:
        # Multiple overlapping figure regions can jointly suppress every line.
        page["warnings"].append("版面区域覆盖全部文字，已保留可编辑文字行，请核对排版。")
        parts = []
        remaining = lines
    parts.extend(remaining)
    results = []
    for p in parts:
        upright = p["bbox"]
        p["bbox"] = to_page(_upright(upright, (360-angle) % 360, iw, ih))
        if p["type"] not in {"table", "image"} and _duplicate(p["bbox"], p["text"], native):
            continue
        if p["type"] in {"table", "image"} and any(_covered(p["bbox"], n["bbox"]) > .55 for n in native):
            continue
        if angle and not whole:
            # Keep the local reading order of a sideways inset relative to its
            # neighbours without changing its hit-test coordinates.
            p["layout_bbox"] = to_page([upright[0]*w/iw, upright[1]*h/ih,
                                         upright[2]*w/iw, upright[3]*h/ih])
        results.append(p)
    return results


def _reading_order(blocks, w):
    """Find a repeated vertical gutter between columns, respecting spanning titles."""
    box = lambda b: b["layout_bbox"]
    blocks.sort(key=lambda b: (box(b)[1], box(b)[0]))
    # OCR splits running heads into boxes whose tops can differ by a few
    # pixels. Within one baseline, read left to right, even on rotated pages.
    start = 0
    while start < len(blocks):
        end = start + 1
        _, y, _, d = box(blocks[start])
        while end < len(blocks):
            _, t, _, u = box(blocks[end])
            if (max(d-y,u-t) > 2*min(d-y,u-t)
                    or min(d,u)-max(y,t) < .55*min(d-y,u-t)):
                break
            end += 1
        blocks[start:end] = sorted(blocks[start:end], key=lambda b: box(b)[0])
        start = end
    if len(blocks) < 4:
        return blocks
    best = None
    for fraction in range(18, 83, 1):
        cut, gap = w*fraction/100, w*.012
        left = [b for b in blocks if box(b)[2] <= cut-gap]
        right = [b for b in blocks if box(b)[0] >= cut+gap]
        if min(len(left), len(right)) < 2:
            continue
        score = min(len(left), len(right)) - 2*(len(blocks)-len(left)-len(right)) - abs(fraction-50)*.01
        if best is None or score > best[0]:
            best = score, cut
    if not best:
        return blocks
    ordered, group = [], []

    def flush():
        left = [b for b in group if box(b)[2] <= best[1]]
        right = [b for b in group if box(b)[0] >= best[1]]
        if min(len(left), len(right)) < 2:
            ordered.extend(group)
            return
        if max(box(left[0])[1], box(right[0])[1]) >= min(box(left[-1])[3], box(right[-1])[3]):
            ordered.extend(group)
            return
        # Very short labels are usually a pair of aligned fields, not prose.
        if sum(box(b)[2]-box(b)[0] for b in group) < w*.12*len(group):
            ordered.extend(group)
            return
        if any(all(len(b.get("text","").strip())<=6 and b["type"] not in {"image","table"}
                   for b in side) and median(box(b)[2]-box(b)[0] for b in side)<.06*w
               for side in (left,right)):
            ordered.extend(group)
            return
        for side, segment in enumerate((left, right)):
            for b in segment:
                b["column"] = side
                ordered.append(b)

    for b in blocks:
        if (box(b)[0] < best[1] < box(b)[2] or b["type"] in {"header", "footer"}
                or b.get("level") == 1 and b["type"] == "heading"):
            flush()
            group.clear()
            ordered.append(b)
        else:
            group.append(b)
    flush()
    return ordered


def _finish(page):
    blocks = page["blocks"]
    if page.get("shapes"):
        shapes.mark_labels(page)
    w, h = page["width"], page["height"]
    rot = page.get("rotation", 0)
    for b in blocks:
        b.setdefault("layout_bbox", _upright(b["bbox"], rot, w, h))
    if rot in {90, 270}:
        w, h = h, w
    page["layout_width"], page["layout_height"] = w, h
    lines = [l for l in blocks if l["type"] == "text" and not l.get("equation")]
    if rot == 0 and len(lines) >= 6 and not page.get("artwork"):
        inferred = _borderless(lines)
        if inferred:
            blocks = [b for b in blocks if not (b["type"] == "text" and not b.get("equation") and any(
                _covered(b["bbox"], t["bbox"]) > .8 for t in inferred))]
            for t in inferred:
                t["layout_bbox"] = list(t["bbox"])
            blocks.extend(inferred)
    lines = [b for b in blocks if b["type"] == "text" and not b.get("equation")]
    sizes = [l.get("style", {}).get("size") or (l["layout_bbox"][3]-l["layout_bbox"][1]) for l in lines]
    standard = typography.body_size(lines) or (median(sizes) if sizes else 11.)
    for b in blocks:
        if b["type"] != "text" or b.get("equation"):
            continue
        x, y, r, d = b["layout_bbox"]
        text = b["text"].strip()
        style = b.get("style", {})
        size = style.get("size", d-y)
        if b.get("on_color"):
            b.update(type="heading", level=2)
        elif (y > .89*h or d < .075*h) and _PAGE_NUMBER.fullmatch(text):
            b["type"] = "footer" if y > .89*h else "header"
        elif (typography.is_heading(b, standard) if b.get("source") == "pdf" and style.get("size")
              else (size >= 1.30*standard or (size > 1.08*standard and style.get("bold"))) and len(text) < 145):
            b["type"] = "heading"
            b["level"] = 1 if size > 1.6*standard else 2
        elif _LIST.match(text):
            b["type"] = "list"
    typography.rank_headings(blocks)
    # Notes on the same baseline as a page number share its header/footer.
    # Leaving them in the body may push a single footer note to a new page.
    margins = [b for b in blocks if b["type"] in {"header", "footer"}]
    for b in lines:
        if b["type"] != "text":
            continue
        x, y, r, d = b["layout_bbox"]
        if y > .89*h or d < .075*h:
            for m in margins:
                _, t, _, u = m["layout_bbox"]
                if abs(d-u) < .45*min(d-y, u-t):
                    b["type"] = m["type"]
                    break
    # Ruled forms already have rows in reading order. Treating aligned fields
    # as prose columns would detach each value from its neighbour.
    page["blocks"] = blocks if page.get("artwork") else _reading_order(blocks, w)
    page["warnings"] = list(dict.fromkeys(page["warnings"]))
    return page


def parse_image(image: Image.Image, index, work: Path, ocr, structure=None):
    """Parse a photo. Its boxes remain in the original image coordinate space."""
    w, h = image.size
    page = _new_page(w, h)
    page["photo"] = True
    image = image.convert("RGB") if image.mode != "RGB" else image
    page["blocks"] = _scan_region(image, [0, 0, w, h], work, ocr, structure, page, whole=True)
    return _finish(page)


def _render(src, index):
    with pdfium.PdfDocument(src) as pdf:
        p = pdf[index]
        try:
            w, h = p.get_size()
            bitmap = p.render(scale=min(3.5, 3300/max(w, h)))
            try:
                return bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
        finally:
            p.close()


def _vector_art(src, index):
    """Render ruling and fills only, never include original lettering or photos."""
    raw = pdfium.raw
    with pdfium.PdfDocument(src) as pdf:
        p = pdf[index]
        for obj in p.get_objects(max_depth=1):
            if obj.type == raw.FPDF_PAGEOBJ_FORM:
                return None  # A nested form could reintroduce its own text.
            if obj.type in (raw.FPDF_PAGEOBJ_TEXT, raw.FPDF_PAGEOBJ_IMAGE):
                if obj.type == raw.FPDF_PAGEOBJ_TEXT and raw.FPDFTextObj_GetTextRenderMode(obj) == 3:
                    return None
                if not raw.FPDFPageObj_SetIsActive(obj, False):
                    return None
        bitmap = p.render(scale=min(4., 3300/max(p.get_size())), draw_annots=False)
        try:
            return bitmap.to_pil().convert("RGB")
        finally:
            bitmap.close()


def _artwork(art, gray, labels, w, h, work):
    """Split sparse ruling into movable bands and stationary vertical lines."""
    ink = gray < 250
    if not ink.any() or ink.mean() > .25:
        return []
    sx, sy = art.width/w, art.height/h
    parts = []

    def intervals(mask):
        changes = np.flatnonzero(np.diff(mask.astype(int), prepend=0, append=0))
        return changes.reshape(-1, 2).tolist()

    def save(x, y, r, d, band=False):
        box = [x/sx, y/sy, r/sx, d/sy]
        part = _image_block(work, art.crop((x, y, r, d)), box)
        if band:
            for label in labels:
                if _covered(label["bbox"], box) > .65:
                    part["row"] = label["row"]
                    break
        parts.append(part)

    vertical = intervals(ink.mean(axis=0) > .5)
    if len(vertical) > 8:
        return []
    for x, r in vertical:
        ys = np.flatnonzero(ink[:, x:r].any(axis=1))
        save(x, int(ys[0]), r, int(ys[-1])+1)
        ink[:, x:r] = False
    bands = intervals(ink.any(axis=1))
    if len(bands) > 40:
        return []
    for y, d in bands:
        xs = np.flatnonzero(ink[y:d].any(axis=0))
        save(int(xs[0]), y, int(xs[-1])+1, d, band=True)
    return parts


def _ruled_page(src, index, pdf_page, page, glyphs, images, overlays, crop, work):
    """Recognize native forms with section rules, aligned fields and side art."""
    w, h = page["width"], page["height"]
    if (pdf_page.rotation or not 40 <= len(glyphs) <= 6000 or len(images) > 24
            or any(_area(b) > .045*w*h for b in images)
            or len(pdf_page.curves) + len(pdf_page.edges) > 400):
        return False
    rules = _unique([e["top"] - pdf_page.cropbox[1] for e in pdf_page.edges
                     if e["width"] > .4*w and e["height"] < 2])
    if len([y for y in rules if .04*h < y < .96*h]) < 2:
        return False
    lines = _native_lines(glyphs, positioned=True)
    if not 8 <= len(lines) <= 180 or _borderless(lines):
        return False
    rows = []
    for line in lines:
        size = line["style"]["size"]
        if not 6 <= size <= 60 or re.search("math|cmmi|cmsy|symbol", line["style"]["font"], re.I):
            return False
        if not rows or abs(rows[-1][0]["baseline"]-line["baseline"]) > .35*size:
            rows.append([])
        rows[-1].append(line)
        line["row"] = len(rows)-1
    paired = sum(len(row) > 1 for row in rows)
    labels = [b for b in lines if min(bytes.fromhex(b["style"]["color"])) > 210]
    # A long gutter with two blocks on most rows indicates actual columns.
    if paired > len(rows)*.45 or (len(labels) < 2 and (paired < 2 or not images)):
        return False
    if not any(b["bbox"][2]-b["bbox"][0] > .55*w for b in lines):
        return False
    photos = []
    for box in images:
        # Word emits transparent bitmaps for shadows behind native glyphs.
        # Only ignore overlays. Keep independent pictures as movable objects.
        if tuple(box) in overlays and any(_covered(b["bbox"], box) > .45 for b in lines):
            continue
        x, y, r, d = box
        side_photo = (d < .35*h and (x > .65*w or r < .35*w)
                      and .5 < (r-x)/(d-y) <= 1.1
                      and any(len(row) > 1 and y < row[0]["baseline"] < d for row in rows))
        if (_area(box) >= .018*w*h and not side_photo
                or any(_overlap(b["bbox"], box) > 0 for b in lines)):
            return False
        photos.append(box)
    try:
        art = _vector_art(src, index)
    except pdfium.PdfiumError:
        return False
    if art is None:
        return False
    sx, sy = art.width/w, art.height/h
    gray = np.asarray(art.convert("L"))
    for b in labels:
        x, y, r, d = b["bbox"]
        bounds = (int(x*sx), int(y*sy), int(r*sx), int(d*sy))
        region = gray[bounds[1]:bounds[3], bounds[0]:bounds[2]]
        if not region.size or np.median(region) > 185:
            return False
        background = np.median(np.asarray(art.crop(bounds)), axis=(0, 1))
        b["on_color"] = "".join(f"{int(channel):02X}" for channel in background)
    artwork = shapes.extract(src, index)
    if artwork:
        # An edited row may grow. Keep a label's own fill and connecting
        # horizontal rules with that row, leaving vertical rails on the page.
        for layer in artwork:
            x, y, r, d = layer["bbox"]
            for label in labels:
                a, t, c, b = label["bbox"]
                if (d-y <= 3*(b-t) and y <= b+3 and d >= t-3
                        and max(a, x) < min(c, r)):
                    layer["row"] = label["row"]
                    break
    else:
        artwork = _artwork(art, gray, labels, w, h, work)
    if not artwork:
        return False
    page["artwork"] = artwork
    page["blocks"] = [b for row in rows for b in sorted(row, key=lambda b: b["bbox"][0])]
    page["blocks"].extend(_image_block(work, crop(box), box) for box in photos)
    return True


def _diagrams(pdf_page, box, page, crop, work):
    """Find dense vector drawings outside tables; don't rasterize page frames."""
    if len(pdf_page.curves) + len(pdf_page.lines) + len(pdf_page.rects) < 6:
        return []
    w, h = page["width"], page["height"]
    scale = 900/max(w, h)
    mask = np.zeros((max(1, int(h*scale)), max(1, int(w*scale))), np.uint8)
    shapes = []
    for shape in pdf_page.curves + pdf_page.lines + pdf_page.rects:
        a, b, c, d = box((shape["x0"], shape["top"], shape["x1"], shape["bottom"]))
        if c-a > .95*w or d-b > .90*h:
            continue
        bounds = [a-1, b-1, c+1, d+1]
        if any(_covered(bounds, t["bbox"]) > .55 for t in page["blocks"]):
            continue
        shapes.append(bounds)
        cv2.rectangle(mask, (round(a*scale), round(b*scale)), (round(c*scale), round(d*scale)), 255, -1)
    components = cv2.findContours(cv2.dilate(mask, np.ones((9, 9), np.uint8)), cv2.RETR_EXTERNAL,
                                  cv2.CHAIN_APPROX_SIMPLE)[0]
    figures = []
    for contour in components:
        x, y, bw, bh = cv2.boundingRect(contour)
        bounds = _clip([x/scale, y/scale, (x+bw)/scale, (y+bh)/scale], w, h)
        if not .006*w*h < _area(bounds) < .55*w*h or min(bw, bh) < 25:
            continue
        if sum(_covered(s, bounds) > .6 for s in shapes) < 6:
            continue
        if any(_overlap(t["bbox"], bounds) > .25*_area(bounds) for t in page["blocks"]):
            continue
        figures.append(_image_block(work, crop(bounds), bounds))
    if figures:
        page["warnings"].append("检测到矢量图表，已保留为局部插图。")
    return figures


def _native_chars(src, index, page):
    """Recover Symbol glyphs whose PDF font dictionary omits all advances."""
    chars = page.dedupe_chars(tolerance=.6, extra_attrs=()).chars
    missing = [c for c in chars if c["width"] == 0 and c["fontname"] == "Symbol"]
    if not missing or page.rotation or any(c["fontname"] == "Symbol" and c["width"] > 0 for c in chars):
        return chars
    # pdfminer may report one identical x for an entire run, and return
    # Latin codes for Greek letters. Use the decoded PDFium run instead.
    raw = pdfium.raw
    recovered = []
    try:
        with pdfium.PdfDocument(src) as pdf:
            pg = pdf[index]
            tp = pg.get_textpage()
            name = ctypes.create_string_buffer(128)
            flags = ctypes.c_int()
            x, y = ctypes.c_double(), ctypes.c_double()
            seen = set()
            for i in range(min(tp.count_chars(), 100000)):
                if not raw.FPDFText_GetFontInfo(tp, i, name, len(name), flags) or name.value != b"Symbol":
                    continue
                code = raw.FPDFText_GetUnicode(tp, i)
                if not 32 <= code <= 0x10ffff or not raw.FPDFText_GetCharOrigin(tp, i, x, y):
                    continue
                key = (code, round(x.value, 2), round(y.value, 2))
                if key in seen or chr(code).isspace():
                    continue
                seen.add(key)
                l, low, r, high = tp.get_charbox(i)
                size = raw.FPDFText_GetFontSize(tp, i)
                if r <= l or size <= 0:
                    continue
                top = page.height + page.mediabox[1]
                recovered.append(dict(missing[0], text=chr(code), size=size,
                                      x0=l, x1=r, y0=low, y1=high, width=r-l, height=high-low,
                                      top=top-high, bottom=top-low, matrix=(1,0,0,1,x.value,y.value)))
    except (pdfium.PdfiumError, ValueError, OverflowError):
        return chars
    # Zero-width entries are ignored by both consumers, even when only
    # some of the symbols can be recovered.
    return chars + recovered


def native_positioned(src,index,equations=(),tables=()):
    """Second layout pass for complex pages with a reliable native text layer."""
    from .equations import visual_box
    with pdfplumber.open(src,pages=[index+1]) as pdf:
        p=pdf.pages[0]
        x,y,r,d=p.cropbox
        if p.rotation or not 12<=len(p.chars)<=25000:
            return []
        glyphs=[]
        special=[]
        regions = [b["bbox"] for b in equations]
        for c in _native_chars(src,index,p):
            box=_clip([c["x0"]-x,c["top"]-y,c["x1"]-x,c["bottom"]-y],r-x,d-y)
            box=visual_box(c,box)
            if _area(box):
                if regions and any(_covered(box, region) > .5 for region in regions):
                    continue
                math_font = re.search(r"CMSY|CMMI|CMEX|Symbol|Math",c.get("fontname",""),re.I)
                cell_symbol = (math_font and re.fullmatch(r"[α-ωΑ-Ωa-zA-Z0-9]", c["text"])
                               and any(_covered(box,t)>.5 for t in tables))
                if (not c.get("upright",True) or _INVALID.search(c["text"])
                        or (math_font and not cell_symbol)):
                    special.append(box)
                else:
                    glyphs.append({**c,"bbox":box})
        # A high fraction of symbols is normal on a derivation page. Keep
        # its editable prose and display equations in the positioned pass.
        math_page = bool(equations) and len(glyphs)>=40 and len(special)<=2*len(glyphs)
        if not math_page and len(special)>len(glyphs)*.3:
            return []
        typography.mark_stroked_text(src,index,glyphs)
        # Keep only long runs of leader dots as graphics. Field names and
        # numbers on both sides remain editable and use their own coordinates.
        from itertools import groupby
        kept=[]
        for symbol,items in groupby(glyphs,key=lambda c:c['text'] if c['text'] in ('.','·','…','_') else ''):
            group=list(items)
            if symbol and len(group)>=8:
                special.extend(c['bbox'] for c in group)
            else:
                kept.extend(group)
        lines=_native_lines(kept,positioned=True,tight=True)
        lines.extend(dict(b, text=b.get("source_text", b["text"])) for b in equations if b["type"] == "text")
        if len(lines)>450:
            return []
        for b in lines:
            b["layout_bbox"]=b["bbox"]
            if _PAGE_NUMBER.fullmatch(b["text"].strip()):
                if b["bbox"][1]>.89*(d-y):
                    b["type"]="footer"
                elif b["bbox"][3]<.075*(d-y):
                    b["type"]="header"
        return _reading_order(lines,r-x),special


def parse_page(src: Path, index: int, work: Path, ocr, structure=None):
    """Parse page *index* (zero-based); direct text extraction is the fast path."""
    with pdfplumber.open(src, pages=[index+1]) as pdf:
        p = pdf.pages[0]
        left, top, right, bottom = p.cropbox
        w, h = right-left, bottom-top
        page = _new_page(w, h)
        raster = None

        def bounds(rect):
            x, y, r, d = rect
            return _clip([x-left, y-top, r-left, d-top], w, h)

        def crop(b):
            nonlocal raster
            if raster is None:
                raster = _render(src, index)
            sx, sy = raster.width/w, raster.height/h
            return raster.crop((int(b[0]*sx), int(b[1]*sy), min(raster.width, int(b[2]*sx+.99)),
                                min(raster.height, int(b[3]*sy+.99))))

        def scan():
            full = [0, 0, w, h]
            page["blocks"] = _scan_region(crop(full), full, work, ocr, structure, page, whole=True)
            return _finish(page)

        glyphs, bad, tilted = [], 0, 0
        if len(p.chars) > 80_000:
            page["warnings"].append("文字对象过多，已改用图像识别。")
            return scan()
        for c in _native_chars(src, index, p):
            b = bounds((c["x0"], c["top"], c["x1"], c["bottom"]))
            if not _area(b) or not c["text"]:
                continue
            if _INVALID.search(c["text"]):
                bad += 1
                continue
            if not c.get("upright", True) or c.get("matrix", (1,))[0] < -.5:
                tilted += 1
            glyphs.append({**c, "bbox": b})
        if (not glyphs and (p.images or p.lines or p.curves or p.rects or bad)
                or tilted > .5*len(glyphs) or bad > .045*len(glyphs)):
            if bad:
                page["warnings"].append("原文字层编码异常，已重新识别。")
            return scan()

        typography.mark_stroked_text(src, index, glyphs)
        images, overlays = [], set()
        for im in p.images:
            b = bounds((im["x0"], im["top"], im["x1"], im["bottom"]))
            if min(b[2]-b[0], b[3]-b[1]) < 3 or _area(b) < 48:
                continue
            if not any(_covered(b, prior) > .96 for prior in images):
                images.append(b)
                if "SMask" in im["stream"].attrs:
                    overlays.add(tuple(b))
        if len(images) > 100:
            page["warnings"].append("图片碎片较多，已合并后识别。")
            return scan()
        tables = []
        if 3 <= len(p.edges) <= 1500:
            from .table_ink import TableInk
            ink = TableInk(p, bounds, _color)
            # The four edges of a background swatch are not rulings. Inset
            # fills in particular would otherwise split a merged header.
            # pdfplumber classifies every non-horizontal line as vertical,
            # including the diagonals of a plot or an illustration.
            straight = p.filter(lambda o: o["object_type"] != "line" or min(o["width"], o["height"]) < .5)
            ruled = straight.filter(lambda o: o["object_type"] != "rect" or o.get("stroke")
                                    or min(o["width"], o["height"]) <= 3) if ink.fills else straight
            grids = ruled.find_tables()
            if not grids and len(ink.fills) >= 3:
                grids = straight.find_tables()
            for t in grids:
                b = bounds(t.bbox)
                if len(t.cells) < 3 or _area(b) < 100:
                    continue
                if not any(_covered(c["bbox"], b) > .6 for c in glyphs):
                    continue
                tblock = _grid_table([bounds(c) for c in t.cells], glyphs, True, ink)
                if tblock:
                    tables.append(tblock)
                elif len(t.cells) > 5 and _area(b) < .7*w*h:
                    tables.append(_image_block(work, crop(b), b))
                    page["warnings"].append("部分复杂表格无法可靠拆分，已保留原图。")
            if sum(len(v) for (axis, _), v in ink.rules.items() if axis == "h") >= 3:
                free = [c for c in glyphs if not any(_covered(c["bbox"], t["bbox"]) > .5 for t in tables)]
                for table in _borderless(_native_lines(free), ink=ink, glyphs=free):
                    if not any(_overlap(table["bbox"], t["bbox"]) for t in tables):
                        tables.append(table)
        if not (tables or bad or tilted) and _ruled_page(src, index, p, page, glyphs, images, overlays, crop, work):
            return _finish(page)
        from .equations import extract_equations, visual_box
        chars = [c for c in glyphs if not any(_covered(c["bbox"], t["bbox"]) > .50 for t in tables)]
        chars, equations = extract_equations(chars, p, bounds, crop, work)
        for c in chars:
            if "CMSY" in c["fontname"]:
                c["bbox"] = visual_box(c, c["bbox"])
        chars = [c for c in chars if _area(c["bbox"])]
        page["blocks"] = tables + equations
        if any(b["type"] == "image" for b in equations):
            page["warnings"].append("部分复杂公式已按原图保留。")
        if p.lines or p.curves or p.rects:
            grids = [b["bbox"] for b in tables if b["type"] == "table"]
            cropped = [b["bbox"] for b in page["blocks"] if b["type"] != "table"]
            layers = shapes.extract(src, index, grids, cropped=cropped)
            if layers:
                page["shapes"] = layers
            else:
                figures = _diagrams(p, bounds, page, crop, work)
                page["blocks"].extend(figures)
                if figures:
                    chars = [c for c in chars if not any(_covered(c["bbox"], f["bbox"]) > .5 for f in figures)]
        for line in _native_lines(chars):
            # Display equations often rely on math fonts and non-linear glyph
            # positioning. Keep those local shapes instead of scrambling them.
            if re.search("math|cmmi|cmsy|symbol", line["style"]["font"], re.I) and len(line["text"]) > 2:
                b = line["bbox"]
                page["blocks"].append(dict(_image_block(work, crop(b), b), equation=True))
                page["warnings"].append("部分公式已按原图保留。")
            else:
                page["blocks"].append(line)
        for b in images:
            if any(_covered(b, t["bbox"]) > .90 for t in tables):
                continue
            inset = [n for n in page["blocks"] if _covered(n["bbox"], b) > .45]
            if _area(b) < .018*w*h or min(b[2]-b[0], b[3]-b[1]) < 24:
                if not inset:
                    page["blocks"].append(_image_block(work, crop(b), b))
                continue
            # A full-page image plus a lone native page number is still a scan.
            # Keep the extracted layer and add only genuinely missing regions.
            if (len(p.images) == 1 and not p.edges and not p.curves and not p.annots
                    and not bad and not tilted and len(inset) == len(page["blocks"])
                    and len(glyphs) >= 160 and len(inset) >= 6
                    and _covered([0,0,w,h], b) >= .99
                    and _verified_text_layer(src,index,crop([0,0,w,h]),(w,h),glyphs,inset)):
                continue
            extra = _scan_region(crop(b), b, work, ocr, structure, page, inset,
                                 whole=_area(b) > .85*w*h)
            for item in extra:
                if item["type"] == "table":
                    page["blocks"] = [n for n in page["blocks"] if n["type"] != "text"
                                      or _covered(n["bbox"], item["bbox"]) < .65]
                page["blocks"].append(item)
        return _finish(page)
