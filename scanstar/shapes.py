"""Keep simple PDF artwork as individual editable Word drawings.

PDFium supplies the paint order and the transforms of the unscaled paths.
Use the existing image fallback for unsupported pages instead of exporting
only part of a drawing, or painting a screenshot over editable lettering.
"""
import ctypes
import io
import math

import pypdfium2 as pdfium
from docx.oxml.ns import qn
from docx.shared import Pt
from lxml import etree

raw = pdfium.raw
_WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"


def _color(obj, getter):
    channels = [ctypes.c_uint() for _ in range(4)]
    if not getter(obj, *channels):
        raise ValueError("Unsupported paint")
    return bytes(c.value for c in channels).hex().upper()


def _point(segment):
    x, y = ctypes.c_float(), ctypes.c_float()
    if not segment or not raw.FPDFPathSegment_GetPoint(segment, x, y):
        raise ValueError("Invalid path point")
    return x.value, y.value


def _rectangle(points):
    return (len(points) in (4, 5) and (len(points) == 4 or points[0] == points[-1])
            and len(set(points)) == 4 and all(
                x == u or y == v for (x, y), (u, v) in zip(points, points[1:] + points[:1])))


def _clipped(obj):
    """Word often emits a page-sized rectangular clip before every object."""
    clip = raw.FPDFPageObj_GetClipPath(obj)
    for i in range(raw.FPDFClipPath_CountPaths(clip)):
        count = raw.FPDFClipPath_CountPathSegments(clip, i)
        if count not in (4, 5):
            return True
        points = [_point(raw.FPDFClipPath_GetPathSegment(clip, i, j)) for j in range(count)]
        if not _rectangle(points):
            return True
        xs, ys = zip(*points)
        x, y, r, d = obj.get_bounds()
        if x < min(xs)-1 or y < min(ys)-1 or r > max(xs)+1 or d > max(ys)+1:
            return True
    return False


def _commands(points, codes):
    """PDFium represents a cubic Bezier by three consecutive control/end points."""
    path = []
    i = 0
    while i < len(codes):
        if codes[i] == raw.FPDF_SEGMENT_MOVETO:
            tag, count = "a:moveTo", 1
        elif codes[i] == raw.FPDF_SEGMENT_LINETO:
            tag, count = "a:lnTo", 1
        elif codes[i:i+3] == [raw.FPDF_SEGMENT_BEZIERTO]*3:
            tag, count = "a:cubicBezTo", 3
        else:
            raise ValueError("Unsupported compound path")
        path.append((tag, points[i:i+count]))
        i += count
    return path


def _path(obj, left, top, matrix):
    count = raw.FPDFPath_CountSegments(obj)
    if not 2 <= count <= 96 or _clipped(obj):
        raise ValueError("Complex path")
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    width = ctypes.c_float()
    if not raw.FPDFPath_GetDrawMode(obj, fill, stroke) or not raw.FPDFPageObj_GetStrokeWidth(obj, width):
        raise ValueError("Invalid path style")
    points, commands = [], []
    for i in range(count):
        segment = raw.FPDFPath_GetPathSegment(obj, i)
        x, y = matrix.on_point(*_point(segment))
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Invalid coordinates")
        points.append((round(x-left, 4), round(top-y, 4)))
        commands.append(raw.FPDFPathSegment_GetType(segment))
        if i < count-1 and raw.FPDFPathSegment_GetClose(segment):
            raise ValueError("Unsupported compound fill")
    xs, ys = zip(*points)
    box = [min(xs), min(ys), max(xs), max(ys)]
    closed = bool(raw.FPDFPathSegment_GetClose(segment))
    if commands[0] != raw.FPDF_SEGMENT_MOVETO:
        raise ValueError("Missing path start")
    if commands[1:] == [raw.FPDF_SEGMENT_LINETO] and stroke.value:
        kind = "line"
    elif (closed or points[-1] == points[0] or not stroke.value) and (
            all(v == raw.FPDF_SEGMENT_LINETO for v in commands[1:]) and _rectangle(points)):
        kind = "rect"
    else:
        kind = "custom"
    style = dict(kind=kind, fill=_color(obj, raw.FPDFPageObj_GetFillColor) if fill.value else None)
    if kind == "custom":
        style.update(path=_commands(points, commands), closed=closed)
    elif kind == "line":
        style["flip"] = (xs[1]-xs[0])*(ys[1]-ys[0]) < 0
    if stroke.value:
        scale = math.sqrt(abs(matrix.a*matrix.d - matrix.b*matrix.c))
        pen = width.value*scale
        if not math.isfinite(pen):
            raise ValueError("Invalid stroke width")
        style.update(stroke=_color(obj, raw.FPDFPageObj_GetStrokeColor),
                     width=max(.25, pen),
                     cap=("flat", "rnd", "sq")[raw.FPDFPageObj_GetLineCap(obj)])
        n = raw.FPDFPageObj_GetDashCount(obj)
        if n:
            if not 0 < n <= 16:
                raise ValueError("Unsupported dash count")
            dash = (ctypes.c_float*n)()
            if not raw.FPDFPageObj_GetDashArray(obj, dash, n):
                raise ValueError("Invalid dash pattern")
            style["dash"] = [round(v*scale/style["width"]*100000) for v in dash] * (2 if n%2 else 1)
    return dict(type="image", text="", bbox=box, vector=style)


def _picture(obj, box, matrix):
    """Use only this image object's pixels, preserving its alpha mask."""
    x, y, r, d = box
    if min(r-x, d-y) <= 0 or _clipped(obj):
        raise ValueError("Clipped image")
    scale = min(3, 2400/max(r-x, d-y))
    original = obj.get_matrix()
    try:
        obj.set_matrix(matrix.scale(scale, scale))
        bmp = obj.get_bitmap(render=True, scale_to_original=False)
    finally:
        obj.set_matrix(original)
    data = io.BytesIO()
    # The returned bitmap owns foreign memory. Let PDFium release its
    # buffer once Pillow's view is gone.
    with bmp.to_pil() as image:
        image.save(data, "PNG")
    data.seek(0)
    return data


def _placement(obj):
    """Compose nested Form XObjects from local coordinates out to the page."""
    bounds, matrix = obj.get_bounds(), obj.get_matrix()
    form = obj.container
    while form is not None:
        transform = form.get_matrix()
        matrix = matrix.multiply(transform)
        bounds = transform.on_rect(*bounds)
        x, y, r, d = bounds
        l, low, right, high = form.get_bounds()
        if x < l-1 or y < low-1 or r > right+1 or d > high+1:
            raise ValueError("Form clips its contents")
        form = form.container
    return bounds, matrix


def _inside(box, regions):
    x, y, r, d = box
    return any(l-2 <= x and r <= right+2 and t-2 <= y and d <= bottom+2
               for l, t, right, bottom in regions)


def _table_rule(layer):
    """TableInk restores axis-aligned ruling and cell shading, not icons."""
    v = layer["vector"]
    x, y, r, d = layer["bbox"]
    if v["kind"] == "rect":
        # Small checkboxes or colour keys inside a cell carry information.
        return not (4 <= min(r-x, d-y) and max(r-x, d-y) <= 16
                    and max(r-x, d-y) < 1.4*min(r-x, d-y))
    if v["kind"] == "line":
        return min(r-x, d-y) < .5
    # Some generators stroke an entire grid in a single path.
    for op, points in v["path"]:
        if op == "a:cubicBezTo":
            return False
        u, w = points[0]
        if op == "a:lnTo" and min(abs(u-x), abs(w-y)) >= .5:
            return False
        x, y = u, w
    return True


def extract(src, index, tables=(), *, cropped=(), include_images=False):
    """Exclude drawings owned by native tables, equations or local crops.

    The normal reading flow already has pictures. Only the page-positioned
    pass needs to include them here, in their original stacking order.
    """
    layers, text, photos = [], [], []
    try:
        with pdfium.PdfDocument(src) as pdf:
            page = pdf[index]
            if page.get_rotation():
                return []
            left, _, _, top = page.get_bbox()
            w, h = page.get_size()
            pictures = 0
            for z, obj in enumerate(page.get_objects(max_depth=6)):
                if z > 5000 or len(layers) >= 96:
                    return []
                if obj.type == raw.FPDF_PAGEOBJ_FORM:
                    if obj.level >= 5 or raw.FPDFPageObj_HasTransparency(obj) or _clipped(obj):
                        return []
                    continue
                (x, y, r, d), matrix = _placement(obj)
                box = [x-left, top-d, r-left, top-y]
                if _inside(box, cropped):
                    continue
                if obj.type == raw.FPDF_PAGEOBJ_TEXT:
                    if raw.FPDFTextObj_GetTextRenderMode(obj) == 3:
                        return []
                    text.append((z, box))
                    continue
                if obj.type == raw.FPDF_PAGEOBJ_PATH:
                    layer = _path(obj, left, top, matrix)
                    x, y, r, d = layer["bbox"]
                    if max(r-x, d-y) < .1 or _inside(layer["bbox"], cropped):
                        continue
                    if _inside(layer["bbox"], tables):
                        if _table_rule(layer):
                            continue
                        # A mark behind the Word table's cell fill disappears.
                        layer["vector"]["front"] = True
                    if x < -1 or y < -1 or r > w+1 or d > h+1:
                        return []
                elif obj.type == raw.FPDF_PAGEOBJ_IMAGE:
                    pictures += 1
                    if pictures > 24 or (r-x)*(d-y) > .65*w*h:
                        return []
                    if not include_images:
                        continue
                    layer = dict(type="image", text="", bbox=box)
                    photos.append((obj, layer, matrix))
                else:
                    return []  # Gradients and patterns need the original renderer.
                layers.append((z, layer))
            # Avoid decoding every photograph on pages without any vectors.
            if len(layers) == len(photos):
                return []
            for obj, layer, matrix in photos:
                layer["image_path"] = _picture(obj, layer["bbox"], matrix)
    except (pdfium.PdfiumError, ValueError, OverflowError):
        return []
    for z, layer in layers:
        if "vector" not in layer:
            continue
        x, y, r, d = layer["bbox"]
        # A shape obscuring earlier lettering belongs in front. Prefer
        # legibility when the same shape also carries a later label.
        last = next((n for n, (l, t, right, bottom) in reversed(text)
                     if x < right and r > l and y < bottom and d > t), None)
        layer["vector"].setdefault("front", last is not None and last < z)
    return [layer for _, layer in layers]


def mark_labels(page):
    """Retain light text only where a filled background was recovered."""
    for block in page["blocks"]:
        x, y, r, d = block["bbox"]
        for shape in reversed(page["shapes"]):
            l, t, right, bottom = shape["bbox"]
            v = shape["vector"]
            if v["fill"] and not v["front"] and l <= (x+r)/2 <= right and t <= (y+d)/2 <= bottom:
                block["over_art"] = True
                break


def _add(parent, tag, **attrs):
    name = "{"+_WPS+"}"+tag[4:] if tag.startswith("wps:") else qn(tag)
    return etree.SubElement(parent, name, {k: str(v) for k, v in attrs.items()})


def _paint(parent, color):
    if not color:
        _add(parent, "a:noFill")
        return
    rgb = _add(_add(parent, "a:solidFill"), "a:srgbClr", val=color[:6])
    if color[6:] != "FF":
        _add(rgb, "a:alpha", val=round(int(color[6:], 16)*100000/255))


def _geometry(parent, v, x, y, cx, cy, scale):
    if v["kind"] != "custom":
        _add(_add(parent, "a:prstGeom", prst=v["kind"]), "a:avLst")
        return
    geom = _add(parent, "a:custGeom")
    for tag in ("a:avLst", "a:gdLst", "a:ahLst", "a:cxnLst"):
        _add(geom, tag)
    _add(geom, "a:rect", l="l", t="t", r="r", b="b")
    path = _add(_add(geom, "a:pathLst"), "a:path", w=cx, h=cy)
    for command, points in v["path"]:
        op = _add(path, command)
        for u, w in points:
            _add(op, "a:pt", x=int(Pt((u-x)*scale)), y=int(Pt((w-y)*scale)))
    if v["closed"]:
        _add(path, "a:close")


def draw(p, block, scale, order, paragraph_top=0):
    """Anchor artwork to the page or to the moving row containing its label."""
    v = block["vector"]
    x, y, r, d = block["bbox"]
    cx, cy = max(1, int(Pt((r-x)*scale))), max(1, int(Pt((d-y)*scale)))
    shape_id = p.part.next_id
    anchor = _add(_add(p.add_run()._r, "w:drawing"), "wp:anchor",
                  distT=0, distB=0, distL=0, distR=0, simplePos=0,
                  relativeHeight=order, behindDoc=int(not v["front"]),
                  locked=0, layoutInCell=1, allowOverlap=1)
    _add(anchor, "wp:simplePos", x=0, y=0)
    for axis, offset in (("H", x), ("V", y)):
        follows_row = axis == "V" and "row" in block
        pos = _add(anchor, "wp:position"+axis, relativeFrom="paragraph" if follows_row else "page")
        _add(pos, "wp:posOffset").text = str(int(Pt(offset*scale - (paragraph_top if follows_row else 0))))
    _add(anchor, "wp:extent", cx=cx, cy=cy)
    _add(anchor, "wp:wrapNone")
    _add(anchor, "wp:docPr", id=shape_id, name=f"Shape {shape_id}")
    data = _add(_add(anchor, "a:graphic"), "a:graphicData", uri=_WPS)
    wsp = _add(data, "wps:wsp")
    _add(wsp, "wps:cNvSpPr")
    props = _add(wsp, "wps:spPr")
    transform = _add(props, "a:xfrm", flipV=int(v.get("flip", False)))
    _add(transform, "a:off", x=0, y=0)
    _add(transform, "a:ext", cx=cx, cy=cy)
    _geometry(props, v, x, y, cx, cy, scale)
    _paint(props, v["fill"])
    line = _add(props, "a:ln", w=min(20116800, int(Pt(v.get("width", 0)*scale))), cap=v.get("cap", "flat"))
    _paint(line, v.get("stroke"))
    if v.get("dash"):
        dash = _add(line, "a:custDash")
        for ink, gap in zip(v["dash"][::2], v["dash"][1::2]):
            _add(dash, "a:ds", d=ink, sp=gap)
    _add(wsp, "wps:bodyPr")
