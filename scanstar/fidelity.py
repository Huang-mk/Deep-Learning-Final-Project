"""Compare real Writer output with the source, retry hard pages using page-relative anchors."""
import io
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2 as cv
import numpy as np
import pypdfium2 as pdfium

from . import word, preview, shapes

log=logging.getLogger(__name__)


def _pixels(pg):
    bmp=pg.render(scale=min(1.5,1400/max(pg.get_size())))
    try:
        return np.array(bmp.to_pil().convert("RGB"))
    finally:
        bmp.close()


def _measure(a,b):
    x,y=_pixels(a),_pixels(b)
    same_size=all(abs(s-t)<.1 for s,t in zip(a.get_size(),b.get_size()))
    equal=same_size and np.array_equal(x,y)
    if abs(x.shape[0]/x.shape[1]-y.shape[0]/y.shape[1])>.01:
        return 0.,False,1.
    if x.shape!=y.shape:
        y=cv.resize(y,(x.shape[1],x.shape[0]))
    # Compare colour as well as geometry. White margins must not inflate
    # the score for a page which lost its ink or coloured backgrounds.
    loss=float(cv.norm(x,y,cv.NORM_L1)/max(1,cv.norm(255-x,cv.NORM_L1)+cv.norm(255-y,cv.NORM_L1)))
    x,y=(cv.cvtColor(pixels,cv.COLOR_RGB2GRAY) for pixels in (x,y))
    e,f=(cv.Canny(im,70,140)>0 for im in (x,y))
    def coverage(m,n):
        if not m.any():
            return float(not n.any())
        return float(cv.dilate(n.astype('uint8'),np.ones((7,7),'uint8'))[m].mean())
    return min(coverage(e,f),coverage(f,e)),equal,loss


def similarity(a,b):
    return _measure(a,b)[0]


def _scores(source,rendered,checks=None):
    with pdfium.PdfDocument(source) as original, pdfium.PdfDocument(rendered) as result:
        scores=[]
        for i in range(min(len(original),len(result))):
            a,b=original[i],result[i]
            try:
                edge,equal,loss=_measure(a,b)
                scores.append(edge)
                if checks is not None:
                    checks.append(dict(page=i+1,pixels_equal=equal,edge=edge,ink_loss=loss))
            finally:
                a.close()
                b.close()
        return len(result),scores


def _lift_labels(im,w,h,labels):
    """Lift isolated, high-confidence labels from a white plot background."""
    sx,sy=im.width/w,im.height/h
    for b in labels:
        x,y,r,d=word._box(b)
        old=b.get("source_text",b["text"])
        if (b.get("confidence",0)<.93 or len(old)<3 or r-x<2*(d-y) or
                len(b["text"])>len(old)*1.1 or any(c in b["text"] for c in "\r\n\t")):
            continue
        # Reject any touching axis, coloured artwork or nonuniform border.
        box=(max(0,int(x*sx)-2),max(0,int(y*sy)-2),
             min(im.width,int(r*sx)+3),min(im.height,int(d*sy)+3))
        tile=np.asarray(im.crop(box))
        if min(tile.shape[:2])<8 or np.ptp(tile,axis=2).max()>12:
            continue
        ink=tile[:,:,0]<220
        if (ink[[0,-1],:].any() or ink[:,[0,-1]].any() or not .03<ink.mean()<.38
                or ink.mean(axis=1).max()>.84):
            continue
        rows,cols=np.where(ink)
        if np.ptp(cols)<.72*ink.shape[1] or np.ptp(rows)<.42*ink.shape[0]:
            continue
        left,right=(box[0]+cols.min())/sx,(box[0]+cols.max()+1)/sx
        top,bottom=(box[1]+rows.min())/sy,(box[1]+rows.max()+1)/sy
        # Use the bitmap ink, not the OCR detector's padded box, as the
        # font reference. Remove it only after a replacement has been built.
        size=min((bottom-top)*1.23,(right-left)/sum(.47 if ord(c)<128 else 1 for c in old))
        if not 6<=size<=36:
            continue
        style={"font":"Arial","size":float(size)}
        b.update(lifted=True,type="text",style=style,baseline=float(bottom-.12*size),
                 layout_bbox=list(map(float,(left,top,right,bottom))),
                 runs=[{"text":b["text"],"style":style,"extent":float(right-left)}])
        im.paste("white",box)


def _art(source,index,special,tables=(),labels=(),cropped=()):
    """Only non-text graphics. Reject scanned backgrounds and invisible text."""
    if not (special or labels):
        layers=shapes.extract(source,index,tables,include_images=True,cropped=cropped)
        if layers:
            return layers
    raw=pdfium.raw
    with pdfium.PdfDocument(source) as pdf:
        pg=pdf[index]
        w,h=pg.get_size()
        graphics=False
        for obj in pg.get_objects(max_depth=12):
            if obj.type==raw.FPDF_PAGEOBJ_FORM:
                if getattr(obj,'level',0)>=11:
                    return None
                continue
            if obj.type==raw.FPDF_PAGEOBJ_TEXT:
                if raw.FPDFTextObj_GetTextRenderMode(obj)==3 or not raw.FPDFPageObj_SetIsActive(obj,False):
                    return None
            else:
                if obj.type==raw.FPDF_PAGEOBJ_PATH and (tables or cropped) and not pg.get_rotation():
                    # Word draws the table grid. Exclude fraction
                    # rules already emitted by the equation as well.
                    left,_,_,top=pg.get_bbox()
                    x,y,r,d=obj.get_bounds()
                    skip_rules = min(abs(r-x),abs(d-y))<=3
                    regions = [*cropped, *tables] if skip_rules else cropped
                    if any(
                        l-4<=x-left and r-left<=right+4 and t-4<=top-d and top-y<=bottom+4
                        for l,t,right,bottom in regions):
                        if not raw.FPDFPageObj_SetIsActive(obj,False):
                            return None
                        continue
                if obj.type==raw.FPDF_PAGEOBJ_IMAGE:
                    x,y,r,d=obj.get_bounds()
                    if abs((r-x)*(d-y))>.65*w*h:
                        return None
                graphics=True
        if not graphics and not special:
            return []
        bmp=pg.render(scale=min(3,2700/max(w,h)),draw_annots=False)
        try:
            im=bmp.to_pil().convert('RGB')
        finally:
            bmp.close()
        if labels:
            _lift_labels(im,w,h,labels)
        if special:
            # Paint only the glyph fragments which cannot be represented as normal text.
            with pdfium.PdfDocument(source) as full:
                bitmap=full[index].render(scale=min(3,2700/max(w,h)),draw_annots=False)
                try:
                    original=bitmap.to_pil().convert("RGB")
                    for l,t,r,b in special:
                        area=(int(l*im.width/w),int(t*im.height/h),
                              int(r*im.width/w+.99),int(b*im.height/h+.99))
                        im.paste(original.crop(area),area)
                finally:
                    bitmap.close()
        mask=im.convert('L').point(lambda p:255 if p<250 else 0)
        rect=mask.getbbox()
        if not rect:
            return []
        data=io.BytesIO()
        im.crop(rect).save(data,'PNG')
        data.seek(0)
        return [dict(type='image',text='',image_path=data,
                     bbox=[v*size/n for v,size,n in zip(rect,(w,h,w,h),im.size*2)])]


def _inside(line,box):
    x,y,r,d=word._box(line)
    l,t,right,bottom=box
    return l<=(x+r)/2<=right and t<=(y+d)/2<=bottom


def _grids(blocks,lines,special):
    """Use real tables only when the complete native contents map to the grid."""
    tables=sorted((b for b in blocks if b["type"]=="table"),key=lambda b:word._box(b)[1])
    bottom=0.
    result=[]
    for b in tables:
        box=word._box(b)
        if not (b.get("row_heights") or b.get("positioned_grid")) or box[1]-bottom<2 or any(
                _inside({"bbox":s},box) for s in special):
            continue
        inside=[line for line in lines if _inside(line,box)]
        expected=preview._letters(b.get("source_text",b["text"]))
        if not inside or expected!=preview._letters("".join(line["text"] for line in inside)):
            continue
        result.append(b)
        lines=[line for line in lines if not _inside(line,box)]
        bottom=box[3]
    return result,lines


def _apply_edits(blocks,lines,tables):
    """Match by both original glyph box and content. Never guess on duplicates."""
    used=set()
    for b in blocks:
        if not b.get("edited") or any(b is t for t in tables):
            continue
        if b["type"]=="table" or b.get("source")!="pdf" or any(c in b["text"] for c in "\r\n\t"):
            return False
        original=b.get("source_text","".join(r["text"] for r in b.get("runs",[])))
        matches=[line for line in lines if line["text"]==original and
                 max(abs(x-y) for x,y in zip(word._box(b),word._box(line)))<.75]
        if len(matches)!=1 or id(matches[0]) in used:
            return False
        line=matches[0]
        used.add(id(line))
        # Large changes need natural wrapping. A frame cannot push the next
        # line out of the way, so preserve all content in the flow layout.
        def units(s):
            return sum(.53 if ord(c)<128 else 1 for c in s)
        if units(b["text"])>units(original)*1.12+.6:
            return False
        line.update(text=b["text"],edited=True)
    return True


def _candidate(page,source,index,*,infer_tables=True):
    if page.get('rotation') or page.get('photo'):
        return None
    blocks=page['blocks']
    from .layout import native_positioned
    equations=[b for b in blocks if b.get("equation")]
    grid_blocks=blocks if infer_tables else [b for b in blocks if not b.get("borderless")]
    native=native_positioned(source,index,equations,[word._box(b) for b in grid_blocks if b["type"]=="table"])
    if not native:
        if (not any(b.get('source')=='ocr' for b in blocks)
            or any(b["type"]=="table" or b.get('source')=='pdf' for b in blocks)):
            return None
        lines=[]
        for b in blocks:
            if b["type"]=="image":
                lines.append(b)
                continue
            if b.get("edited") and ("\n" in b["text"] or len(b["text"])>len(b.get("source_text",""))*1.12):
                return None
            x,y,r,d=word._box(b)
            units=sum(.53 if ord(c)<128 else 1 for c in b['text'])
            size=max(4,min((r-x)/max(1,units),(d-y)*.94))
            lines.append({**b,"style":{"size":size},"baseline":y+.5*(d-y)+.34*size})
        return {**page,'positioned':True,'blocks':lines}
    lines,special=native
    if not lines:
        return None
    # The tighter second pass may split a title at a large space. Retain the
    # original heading level on the first fragment only, avoiding duplicate TOC entries.
    for b in blocks:
        if b["type"] not in ("heading", "list"):
            continue
        parts=[line for line in lines if _inside(line, word._box(b)) and not line.get("equation")]
        if parts:
            first=min(parts,key=lambda item: word._box(item)[0])
            first["type"]=b["type"]
            if b["type"]=="heading":
                first["level"]=b["level"]
                if b.get("tag_level"):
                    first["tag_level"]=b["tag_level"]
    tables,lines=_grids(grid_blocks,lines,special)
    # The OCR reader may have rotated a chart to recognize its y-axis.
    # The backing bitmap is in source coordinates, never reading coordinates.
    labels=[dict(b,layout_bbox=b["bbox"]) for b in blocks if b.get("source")=="ocr"]
    if not _apply_edits([b for b in blocks if b.get("source")!="ocr"],lines,tables):
        return None
    from .layout import _overlap
    isolated=[b for b in labels if not any(_overlap(word._box(b),word._box(line)) for line in lines+tables)
              and not any(_overlap(word._box(b),s) for s in special)]
    owned=[word._box(t) for t in tables if not t.get("borderless")]
    art=_art(source,index,special,owned,isolated,cropped=[word._box(b) for b in equations])
    if art is None:
        return None
    art.extend(b for b in equations if b["type"]=="image")
    retained=[b for b in labels if not b.get("lifted")]
    if any(b.get("edited") for b in retained):
        return None
    if art:
        for line in lines:
            line["over_art"]=True
    # Preserve text order when copying from Word, including table captions.
    for insert in tables+[b for b in labels if b.get("lifted")]:
        index_in_story=next((i for i,line in enumerate(lines)
                             if word._box(line)[1]>word._box(insert)[1]),len(lines))
        lines.insert(index_in_story,insert)
    return {**page, 'positioned':True,'blocks':lines+art,'special_count':len(special)+len(retained)}


def _keep_structure(page):
    # Preserve editable tables and genuine Word sections when the existing
    # document paginates correctly. Anchoring turns them into individual lines.
    blocks=page["blocks"]
    if any(b['type']=='table' for b in blocks):
        return True
    # Lists numbered in a narrow margin can masquerade as a two-column body.
    for side in (0,1):
        widths=[word._box(b)[2]-word._box(b)[0] for b in blocks if b.get("column")==side]
        if not widths or np.median(widths)<page["width"]*.14:
            return False
    return True


def _select(target,pages,source,warnings,metrics):
    """Compare like-for-like pages, keeping the original pair until validated."""
    original=target.with_suffix('.pdf')
    count,scores=_scores(source,original,metrics)
    candidates=list(pages)
    changed=[]
    for i,page in enumerate(pages):
        if count==len(pages) and not warnings and scores[i]>=.975:
            continue
        table_count=sum(b["type"]=="table" for b in page["blocks"])
        protect=count==len(pages) and not warnings and _keep_structure(page)
        if protect and not table_count:
            continue
        fitted=_candidate(page,source,i)
        if not fitted:
            continue
        if protect and table_count!=sum(b["type"]=="table" for b in fitted["blocks"]):
            continue
        candidates[i]=fitted
        changed.append(i)
    if not changed:
        return warnings,pages,count
    with TemporaryDirectory(dir=target.parent,prefix="fit-") as tmp:
        doc=Path(tmp)/'fixed.docx'
        # Exclude candidates that made an individual page worse. Re-render
        # the combined file once because section breaks can affect neighbours.
        for attempt in range(2):
            word.write_docx(candidates,doc)
            notes=preview.render_docx(doc,candidates)
            pdf=doc.with_suffix('.pdf')
            if not pdf.exists():
                break
            if notes:
                # A grouped frame may wrap with a different installed font.
                # Retry with line anchors. If the source already overflowed,
                # remove unconfirmed borderless grids on the same retry.
                if not attempt:
                    for i in changed:
                        if count!=len(pages) and any(b.get("borderless") for b in candidates[i]["blocks"]):
                            fallback=_candidate(pages[i],source,i,infer_tables=False)
                            if fallback:
                                candidates[i]=fallback
                        candidates[i]["separate_frames"]=True
                    continue
                break
            details=[]
            n,alt=_scores(source,pdf,details)
            if n!=len(pages):
                break
            if n==count:
                reject=[]
                for i in changed:
                    gain=alt[i]-scores[i]
                    ink_gain=metrics[i]["ink_loss"]-details[i]["ink_loss"]
                    # Line art can be offset by a single stroke in one
                    # renderer. Recover a missing colour panel in that case.
                    colour_recovered=ink_gain>.25 and gain>-.2
                    if not colour_recovered and (gain<-.025 or (gain<.01 and ink_gain<.035) or ink_gain<-.12):
                        reject.append(i)
                if reject:
                    if attempt or len(reject)==len(changed):
                        break
                    for i in reject:
                        candidates[i]=pages[i]
                        changed.remove(i)
                    continue
                if any(a<b-.04 for j,(a,b) in enumerate(zip(alt,scores)) if j not in changed):
                    break
            doc.replace(target)
            pdf.replace(original)
            metrics[:]=details
            for i in changed:
                pages[i]["positioned_export"]=True
            return notes,candidates,n
    return warnings,pages,count


def render(target,pages,source=None,checks=None):
    """Check the actual output. A metric for a page is valid only with 1:1 pagination."""
    for page in pages:
        page.pop("positioned_export",None)
    warnings=preview.render_docx(target,pages)
    if not source or source.suffix!='.pdf' or not target.with_suffix('.pdf').is_file():
        return warnings
    try:
        metrics=[]
        warnings,chosen,count=_select(target,pages,source,warnings,metrics)
        if checks is not None and count==len(pages):
            for page,m in zip(chosen,metrics):
                blocks=page["blocks"]
                checks.append(dict(page=m["page"],pixels_equal=m["pixels_equal"],
                                   positioned=bool(page.get("positioned")),
                                   raster_text=bool(page.get("special_count") or any(
                                       b.get("equation") and b["type"]=="image" for b in blocks)),
                                   tables=sum(b["type"]=="table" for b in blocks),
                                   editable_chars=sum(len("".join(b["text"].split()))
                                                      for b in blocks if b["type"]!="image"),
                                   graphics=bool(page.get("special_count") or page.get("artwork") or page.get("shapes")
                                                 or any(b["type"]=="image" for b in blocks))))
    except Exception:
        log.exception("Page fidelity comparison failed")
        warnings.append("无法完成原稿对照，请检查 Word 预览。")
    return warnings
