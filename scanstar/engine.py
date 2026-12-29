"""Single-job document engine. Public page views never contain file paths."""
import io
from pathlib import Path
from uuid import uuid4

import pikepdf as pk
import pypdfium2 as pdfium
from PIL import Image,ImageOps,UnidentifiedImageError

from . import layout,word
from .compress import inspect_pdf,compress
from .vision import Reader


class InputError(Exception):
    pass


def _open_image(src):
    try:
        with Image.open(src) as im:
            if im.format not in ("PNG","JPEG") or im.width*im.height>40_000_000:
                raise InputError("请使用 4000 万像素以内的 JPG 或 PNG 图片。")
            return ImageOps.exif_transpose(im).convert("RGB")
    except (OSError,Image.DecompressionBombError,UnidentifiedImageError) as exc:
        raise InputError("图片无法读取，请检查文件是否完整。") from exc


def analyze(src:Path):
    if src.suffix==".pdf":
        try:
            with src.open("rb") as stream:
                if b"%PDF-" not in stream.read(1024):
                    raise InputError("没有发现有效的 PDF 文件头。")
            return inspect_pdf(src)
        except pk.PasswordError as exc:
            raise InputError("文件已加密，请使用解锁后的 PDF。") from exc
        except ValueError as exc:
            raise InputError(str(exc)) from exc
        except (pk.PdfError,RuntimeError,AttributeError,TypeError) as exc:
            raise InputError("PDF 结构损坏或无法解析，请检查文件。") from exc
    image=_open_image(src)
    n=src.stat().st_size
    return 1,dict(image_count=1,image_bytes=n,text_bytes=0,duplicate_count=0,
                  savings_estimate=0,images=[dict(width=image.width,height=image.height,
                  format=src.suffix[1:].upper(),bytes=n,page=1)])


def parse(src,index,work,rotation=None,unwarp=False,**options):
    reader=Reader(rotation,photo=src.suffix!=".pdf",unwarp=unwarp,**options)
    if src.suffix==".pdf" and rotation is None:
        page=layout.parse_page(src,index,work,reader.read,reader.structure)
    else:
        if src.suffix==".pdf":
            with pdfium.PdfDocument(src) as pdf:
                p=pdf[index]
                image=p.render(scale=min(3.5,3100/max(p.get_size()))).to_pil().convert("RGB")
        else:
            image=_open_image(src)
            image.thumbnail((4200,4200),Image.Resampling.LANCZOS)
        if reader.photo:
            # Segment and order text on the corrected sheet. Warped source
            # rectangles can be many times taller than one line, which would
            # otherwise break paragraph grouping and interleave columns.
            rows=reader.read(image,project=False)
            aligned,prepared,inverse,angle=reader.prepare(image)
            flat=Image.fromarray(aligned[:,:,::-1])
            page=layout.parse_image(flat,index,work,
                    lambda _:rows,
                    lambda _:reader.structure(image,project=False))
            # Keep layout_bbox for DOCX and return source bbox for hit testing.
            reader._original(page["blocks"],prepared,inverse,image)
            page.update(width=image.width,height=image.height,rotation=angle)
        else:
            page=layout.parse_image(image,index,work,reader.read,reader.structure)
    for b in page["blocks"]:
        b["id"]=uuid4().hex
        b.setdefault("text","")
    page["warnings"]+=reader.warnings
    page["processing"]=reader.stats
    return page


def visible(page):
    return dict(width=page["width"],height=page["height"],warnings=page["warnings"],
        processing=page.get("processing",[]),
        blocks=[dict(id=b["id"],type=b["type"],text=b["text"],bbox=list(map(float,b["bbox"])),
                     confidence=float(b.get("confidence",1.)),candidates=b.get("candidates",[]),
                     edited=b.get("edited",False)) for b in page["blocks"]])


def restore_edits(old,new):
    """Never discard a manual change when re-OCR merges or splits lines."""
    unused=list(new["blocks"])
    def rect(page,b):
        return [v/page["width" if i%2==0 else "height"] for i,v in enumerate(b["bbox"])]
    for b in old["blocks"]:
        if not b.get("edited"):
            continue
        bounds=rect(old,b)
        def distance(c):
            return sum(abs(x-y) for x,y in zip(bounds,rect(new,c)))
        choices=[c for c in unused if c["type"]!="image" and (b["type"]=="table")== (c["type"]=="table")]
        item=min(choices,key=distance,default=None)
        if item and distance(item)<.14:
            item.update(source_text=item["text"],text=b["text"],edited=True,id=b["id"])
            unused.remove(item)
        else:
            restored={**b,"bbox":[v*new["width" if i%2==0 else "height"] for i,v in enumerate(bounds)]}
            new["blocks"].append(restored)
            new["warnings"].append("有校对内容无法自动匹配，已保留在本页末尾，请复核。")


def export(job,fmt):
    target=job.work/(uuid4().hex+"."+fmt)
    preview=False
    meta={}
    if fmt=="txt":
        body="\n\n".join("\n".join(b["text"] for b in pg["blocks"] if b["type"]!="image") for pg in job.pages)
        target.write_text(body,encoding="utf-8-sig")
    else:
        job.update(87,"正在生成可编辑的 Word 文档")
        word.write_docx(job.pages,target)
        job.update(94,"正在渲染 Word 并检查排版")
        from .fidelity import render
        checks=[]
        job.warnings+=render(target,job.pages,job.src if job.kind=="pdf-to-word" else None,checks)
        if checks:
            meta["layout_checks"]=checks
        fixed=[i+1 for i,p in enumerate(job.pages) if p.get("positioned_export")]
        if fixed:
            job.warnings.append("第 "+"、".join(map(str,fixed[:12]))+(" 等" if len(fixed)>12 else "")+
                                " 页按原稿定位，适合局部改字。大幅增删后请检查相邻文字和表格。")
            if any(c["positioned"] and c["tables"]<sum(b["type"]=="table" for b in job.pages[c["page"]-1]["blocks"])
                   for c in checks):
                job.warnings.append("部分表格按文字行定位，无法整表增删行列。")
        if any(not c["editable_chars"] for c in checks):
            job.warnings.append("有页面未能提取可编辑文字，请检查识别结果。")
        preview=target.with_suffix(".pdf").is_file()
    job.finish_file(target,preview,meta)


def process(job,action,data):
    if action=="export":
        export(job,data["format"])
    elif action=="reprocess":
        index=data["page"]
        job.update(20,f"正在重新识别第 {index+1} 页")
        page=parse(job.src,index,job.work,data["rotation"],job.unwarp,ocr_mode=job.ocr_mode)
        restore_edits(job.pages[index],page)
        job.pages[index]=page
        job.invalidate()
        if job.kind=="pdf-to-word":
            export(job,"docx")
    else:
        job.update(3,"正在分析文件结构和图片资源")
        job.page_count,job.analysis=analyze(job.src)
        if job.kind=="analyze":
            return
        if job.kind=="compress":
            path=job.work/"compressed.pdf"
            warnings,quality=compress(job.src,path,job.mode,job.update,job.target_bytes)
            job.warnings+=warnings
            job.finish_file(path,True,quality)
            return
        for index in range(job.page_count):
            job.update(6+int(79*index/job.page_count),f"正在处理第 {index+1} / {job.page_count} 页")
            job.pages.append(parse(job.src,index,job.work,unwarp=job.unwarp,ocr_mode=job.ocr_mode))
        if job.kind=="pdf-to-word":
            export(job,"docx")
