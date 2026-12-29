"""Recover isolated equations before the normal PDF line splitter loses scripts."""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from statistics import median

import cv2
import numpy as np
from docx.oxml.ns import qn
from docx.shared import Pt
from lxml import etree

from .layout import _INVALID, _covered, _font, _image_block, _union

_MATH_FONT = re.compile(r"Math|CMMI|CMSY|CMEX|Symbol|STIX", re.I)
_TEX = re.compile(r"CM(MI|SY|EX|R)\d|LM(Math|Roman)", re.I)
_RELATION = re.compile(r"[=≈≠≡≤≥∝→⇔∼≃≅]")
_COMPLEX = re.compile(r"[√∛∜∑∫∬∭∮∏⋃⋂⎛-⎭]")
_SYMBOLS = re.compile(r"[0-9A-Za-zα-ωΑ-Ω\u2100-\u214f\U0001d400-\U0001d7ff"
                      r"\s.,′'()+×÷±∓−*/·∞∂∇π!%<>=≈≠≡≤≥∝→⇔∼≃≅\[\]{}|\-]+")
_SCRIPT = {"sup": "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", "sub": "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₙᵢ"}
_BASE = "0123456789+-=()ni"
_FROM_SCRIPT = {char: (level, normal) for level, chars in _SCRIPT.items()
                for char, normal in zip(chars, _BASE)}
_TO_SCRIPT = {level: str.maketrans(_BASE, chars) for level, chars in _SCRIPT.items()}
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def _baseline(c):
    return c["bbox"][3] + c["y0"] - c["matrix"][5]


def visual_box(c, box):
    """Correct the oversized Computer Modern symbol descent before cropping."""
    x, y, r, d = box
    if "CMSY" in c["fontname"] and c["matrix"][5]-c["y0"] > .6*c["size"]:
        baseline = d+c["y0"]-c["matrix"][5]
        return [x, max(0, baseline-.75*c["size"]), r, max(0, baseline+.25*c["size"])]
    return box


def _rows(chars):
    """Allow a smaller neighbouring glyph above or below the main baseline."""
    rows = []
    for c in sorted(chars, key=lambda c: c["bbox"][1]):
        _, y, _, d = c["bbox"]
        for row in reversed(rows[-4:]):
            _, t, _, b = row[0]["bbox"]
            if min(d, b)-max(y, t) >= .47*min(b-t, d-y):
                if d-y > b-t:
                    row[0] = c
                row[1].append(c)
                break
        else:
            rows.append([c, [c]])
    for main, row in rows:
        group = []
        for c in sorted(row, key=lambda c: c["bbox"][0]):
            if group and c["bbox"][0]-group[-1]["bbox"][2] > 1.15*main["size"]:
                yield group
                group = []
            if group or c["text"].strip():
                group.append(c)
        if group:
            yield group


def _looks_like_math(text):
    """A textual label, heading, address, or sentence must remain ordinary text."""
    return (_SYMBOLS.fullmatch(text)
            and not re.match(r"(?:ID|PIN|SKU|NO|REF)\s*=", text, re.I)
            and not re.search(r"[A-Za-z]{4,}", text)
            and re.search(r"[A-Za-z0-9α-ωΑ-Ω\U0001d400-\U0001d7ff]", text))


def _tokens(chars, baseline, size):
    result = []
    for c in chars:
        shift = _baseline(c) - baseline
        level = ""
        if c["size"] <= size*.90:
            if abs(shift) < .05*size:
                # PDF text rise (Ts) moves the glyph without changing its matrix.
                shift = c["bbox"][3] - .22*c["size"] - baseline
            if abs(shift) > .14*size:
                level = "sub" if shift > 0 else "sup"
        for char in c["text"]:
            script, value = _FROM_SCRIPT.get(char, (level, char))
            if result and result[-1]["script"] == script:
                result[-1]["text"] += value
            else:
                result.append(dict(script=script, text=value))
    return result


def _linear(tokens):
    return "".join(t["text"].translate(_TO_SCRIPT.get(t["script"], {})) for t in tokens)


def _block(chars, main, tokens):
    text = _linear(tokens)
    style = _font(main)
    return dict(type="text", source="pdf", confidence=1., text=text, source_text=text,
                baseline=_baseline(main), style=style, runs=[dict(text=text, style=style)],
                bbox=_union([c["bbox"] for c in chars]), equation=True, math=tokens)


def _picture_box(chars, extra=()):
    # Cover the stroke as well as its glyphs. A fraction bar can project past
    # the glyphs on either side, and italic glyphs can overhang their advance.
    x, y, r, d = _union([c["bbox"] for c in chars] + list(extra))
    return [max(0, x-1), max(0, y-1), r+1, d+1]


def _picture(chars, crop, work, extra=()):
    box = _picture_box(chars, extra)
    return dict(_image_block(work, crop(box), box), equation=True)


def _tex_displays(chars, page, bounds, crop, work, used):
    """Keep a TeX display with large delimiters, limits or accents in one piece.

    TeX fonts can encode a large operator as an unmapped glyph. Use its box
    for grouping even if there is no usable Unicode character for the operator.
    """
    if not any(_TEX.search(c["fontname"]) for c in chars):
        return
    glyphs = [c for c in chars if _TEX.search(c["fontname"])]
    for c in page.chars:
        if _TEX.search(c["fontname"]) and _INVALID.search(c["text"]):
            box = bounds((c["x0"], c["top"], c["x1"], c["bottom"]))
            if box[0] < box[2] and box[1] < box[3]:
                glyphs.append(dict(c, bbox=box))
    l, t, r, b = page.cropbox
    scale = min(2, 1800/max(r-l, b-t))
    mask = np.zeros((round((b-t)*scale)+1, round((r-l)*scale)+1), np.uint8)

    for c in glyphs:
        x, y, right, d = visual_box(c, c["bbox"])
        dx = .82*c["size"]
        # The extension font positions a large operator by its top segment.
        # Join the limits below that segment even if its own box stops early.
        dy = .12*c["size"]
        if "CMEX" in c["fontname"]:
            d += c["size"]
        cv2.rectangle(mask, (round((x-dx)*scale), round((y-dy)*scale)),
                      (round((right+dx)*scale), round((d+dy)*scale)), 1, -1)
    for rule in page.lines:
        if 4 < rule["width"] < 220 and rule["height"] < 1.8:
            x, y, right, d = bounds((rule["x0"], rule["top"], rule["x1"], rule["bottom"]))
            cv2.rectangle(mask, (round(x*scale), round((y-2)*scale)),
                          (round(right*scale), round((d+2)*scale)), 1, -1)
    _, marks = cv2.connectedComponents(mask)
    groups = defaultdict(list)
    for c in glyphs:
        x, y = visual_box(c, c["bbox"])[:2]
        groups[marks[max(0, round(y*scale)), round(x*scale)]].append(c)
    for group in groups.values():
        if len(group) < 5 or len(group) > 240:
            continue
        text = "".join(c["text"] for c in group)
        if not re.search(r"[=←→≈≤≥]", text) or not (
                re.search(r"[¯∈∑∫√]", text) or any("CMEX" in c["fontname"] for c in group)):
            continue
        if re.search(r"[a-zA-Z]{7,}", text):
            continue
        x, y, right, d = _union([visual_box(c, c["bbox"]) for c in group])
        size = max(c["size"] for c in group)
        if d-y > 7*size or right-x < 2*size:
            continue
        # Reject inline expressions. Include a normal-font minus or a word
        # inside a cases construct, but never cut neighbouring prose in half.
        region = [x-1, y-1, right+1, d+1]
        inside = []
        for c in chars:
            a, top, end, bottom = visual_box(c, c["bbox"])
            if (bottom <= y or top >= d or end < x-size or a > right+size
                    or not c["text"].strip()):
                continue
            if _covered((a, top, end, bottom), region) > .5:
                inside.append(c)
            elif c["text"].isalpha() and y < (top+bottom)/2 < d:
                break
        else:
            if inside and not any(id(c) in used for c in inside):
                used.update(map(id, inside))
                yield _picture([dict(c, bbox=visual_box(c, c["bbox"])) for c in group+inside], crop, work)


def _fractions(chars, page, bounds, crop, work, used):
    """Recognize short rules with centred arguments on both sides, outside tables."""
    if not (0 < len(page.lines) + len(page.rects) <= 500):
        return
    by_y = sorted(chars, key=lambda c: c["bbox"][1])
    tops = [c["bbox"][1] for c in by_y]
    for rule in page.lines + page.rects:
        if not 4 <= rule["width"] <= 180 or rule["height"] > 1.8:
            continue
        bar = bounds((rule["x0"], rule["top"], rule["x1"], rule["bottom"]))
        x, t, r, b = bar
        y = (t+b)/2
        top, bottom, side = [], [], []
        for c in by_y[bisect_left(tops, y-65):bisect_right(tops, y+24)]:
            l, a, right, d = c["bbox"]
            if not a-24 <= y <= d+24 or id(c) in used or not c["text"].strip():
                continue
            delta = ((a+d)/2-y) / max(.1, c["size"])
            if x <= (l+right)/2 <= r and .32 <= abs(delta) <= 1.25:
                (top if delta < 0 else bottom).append(c)
            elif abs(delta) < .36:
                side.append(c)
        if not top or not bottom:
            continue
        above, below = (_union([c["bbox"] for c in group]) for group in (top, bottom))
        if (any(abs(box[0]+box[2]-x-r) > .28*(r-x)+2 for box in (above, below))
                or max(box[2]-box[0] for box in (above, below)) < .42*(r-x)):
            continue
        # Join nearby parts of the same equation (e.g. "y =" and "+ 1").
        left, right = [], []
        for direction, group in ((-1, left), (1, right)):
            edge = x if direction < 0 else r
            for c in sorted(side, key=lambda c: direction*c["bbox"][0]):
                l, _, end, _ = c["bbox"]
                if direction*((l+end)/2-edge) < 0:
                    continue
                if (edge-end if direction < 0 else l-edge) > 1.2*c["size"]:
                    break
                group.append(c)
                edge = l if direction < 0 else end
        left.reverse()
        for group in (top, bottom):
            group.sort(key=lambda c: c["bbox"][0])
        parts = ["".join(c["text"] for c in group) for group in (left, top, bottom, right)]
        before, num, den, after = parts
        full = "".join(parts)
        all_chars = left+top+bottom+right
        if (not _looks_like_math(full) or not (_RELATION.search(full) or
                re.search(r"[+×÷±−*/]", full) or any(_MATH_FONT.search(c["fontname"]) for c in all_chars)
                or (not left and not right and len(num) == len(den) == 1))):
            continue
        # A raised exponent beside the fraction can be outside the baseline
        # band but inside the crop. The positioned pass suppresses every glyph
        # in that region, so only emit OMML when all of them are accounted for.
        region = _picture_box(all_chars, [bar])
        parsed = set(map(id, all_chars))
        missing = [c for c in chars if id(c) not in parsed and c["text"].strip()
                   and _covered(visual_box(c, c["bbox"]), region) > .5]
        if any(id(c) in used for c in missing):
            continue
        all_chars.extend(missing)
        picture = _picture(all_chars, crop, work, [bar])
        used.update(map(id, all_chars))
        if missing or any(max(map(_baseline, g))-min(map(_baseline, g)) > .14*g[0]["size"]
                          for g in (top, bottom, left+right) if g):
            yield picture
            continue
        tokens = [dict(script="", text=before),
                  dict(script="fraction", text=f"({num})/({den})", num=num, den=den),
                  dict(script="", text=after)]
        main = (left+right or top)[0]
        block = _block(all_chars, main, tokens)
        block.update(math_image=picture["image_path"], bbox=picture["bbox"],
                     baseline=y+.28*main["size"])
        yield block


def extract_equations(chars, page, bounds, crop, work):
    """Return remaining native glyphs and disjoint, self-contained display blocks."""
    if not chars or page.rotation:
        return chars, []
    used = set()
    blocks = list(_tex_displays(chars, page, bounds, crop, work, used))
    blocks.extend(_fractions(chars, page, bounds, crop, work, used))
    remaining = [c for c in chars if id(c) not in used]
    if not any(_RELATION.search(c["text"]) or _COMPLEX.search(c["text"])
               or c["text"] in "+×÷±−" for c in remaining):
        return remaining, blocks
    for row in _rows(remaining):
        while row and not row[-1]["text"].strip():
            row.pop()
        if len(row) < 2 or len(row) > 180:
            continue
        original = "".join(c["text"] for c in row)
        special = any(_MATH_FONT.search(c["fontname"]) for c in row)
        if not (special or _RELATION.search(original) or _COMPLEX.search(original)
                or re.search(r"[+×÷±−]", original)):
            continue
        main = max(row, key=lambda c: c["size"])
        size = main["size"]
        baseline = median(_baseline(c) for c in row if c["size"] >= .92*size)
        tokens = _tokens(row, baseline, size)
        text = "".join(t["text"] for t in tokens).strip()
        complex_math = _COMPLEX.search(text)
        if not _looks_like_math(_COMPLEX.sub("", text)):
            continue
        if any(text.count(a) != text.count(b) for a, b in ("()", "[]", "{}")):
            continue
        if not (complex_math or _RELATION.search(text) or
                ((special or len(tokens) > 1) and re.search(r"[+×÷±−]", text))):
            continue
        # Unsupported constructs stay together in one local figure. Never
        # move the limits of an integral into a neighbouring text paragraph.
        if (complex_math or tokens[0]["script"]
                or any(a["script"] and b["script"] for a, b in zip(tokens, tokens[1:]))):
            block = _picture(row, crop, work)
        else:
            block = _block(row, main, tokens)
            block["baseline"] = baseline
        blocks.append(block)
        used.update(map(id, row))
    return [c for c in chars if id(c) not in used], blocks


def _math_run(parent, text, size):
    if text:
        run = etree.SubElement(parent, qn("m:r"))
        props = etree.SubElement(run, qn("w:rPr"))
        etree.SubElement(props, qn("w:sz")).set(qn("w:val"), str(round(2*size)))
        etree.SubElement(run, qn("m:t")).text = text


def _omml(parent, tokens, size):
    math = etree.SubElement(parent, qn("m:oMath"))
    previous = ""
    for token in tokens:
        text, script = token["text"], token["script"]
        if not script:
            _math_run(math, previous, size)
            previous = text
        elif script == "fraction":
            _math_run(math, previous, size)
            previous = ""
            fraction = etree.SubElement(math, qn("m:f"))
            for name in ("num", "den"):
                _math_run(etree.SubElement(fraction, qn("m:"+name)), token[name], size)
        else:
            _math_run(math, previous[:-1], size)
            node = etree.SubElement(math, qn("m:s"+script.title()))
            _math_run(etree.SubElement(node, qn("m:e")), previous[-1:], size)
            _math_run(etree.SubElement(node, qn("m:"+script)), text, size)
            previous = ""
    _math_run(math, previous, size)


def write_equation(p, block, scale):
    """Use the mathematical structure only while the transcription still matches."""
    if not block.get("math") or block["text"] != block["source_text"]:
        return False
    from .word import _font as style_run

    size = max(5.5, min(60., block["style"]["size"]*scale))
    # Writer-only installations without LibreOffice Math can silently drop
    # OMML. Readers consume exactly one of the two branches, never both.
    alternate = etree.SubElement(p._p, _MC+"AlternateContent")
    choice = etree.SubElement(alternate, _MC+"Choice", Requires="m")
    _omml(choice, block["math"], size)
    fallback = etree.SubElement(alternate, _MC+"Fallback")
    if block.get("math_image"):
        run = p.add_run()
        x, _, r, _ = block["bbox"]
        run.add_picture(block["math_image"], width=Pt((r-x)*scale))
        fallback.append(run._r)
    else:
        for token in block["math"]:
            run = p.add_run(token["text"])
            style_run(run, block["style"], size, block.get("over_art"))
            if token["script"] == "sup":
                run.font.superscript = True
            elif token["script"] == "sub":
                run.font.subscript = True
            fallback.append(run._r)
    return True
