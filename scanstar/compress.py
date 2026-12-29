"""Lossless structural optimization and conservative image transcoding.

Always validate the saved PDF, not just the images before insertion.
"""
import hashlib
import io
import math
import shutil
from tempfile import TemporaryDirectory
import zlib
from pathlib import Path

import cv2 as cv
import numpy as np
import pikepdf as pk
import pypdfium2 as pdfium
from PIL import Image
from rapidfuzz.distance import Levenshtein

from .vision import recognize_lite


def inspect_pdf(src):
    images=[]
    hashes=set()
    seen=set()
    duplicate=possible=total=text_bytes=0
    with pk.open(src,attempt_recovery=False) as pdf:
        if pdf.is_encrypted:
            raise ValueError("暂不支持加密 PDF，请先解锁文件。")
        if not 0<len(pdf.pages)<=150:
            raise ValueError("请使用 1 至 150 页的 PDF。")
        for index,page in enumerate(pdf.pages):
            box=list(map(float,page.cropbox))
            if not all(math.isfinite(n) for n in box) or not 0<abs((box[2]-box[0])*(box[3]-box[1]))<40_000_000:
                raise ValueError("页面尺寸异常。")
            stream=page.obj.get("/Contents")
            for c in (stream if isinstance(stream,pk.Array) else [stream]):
                if isinstance(c,pk.Stream):
                    text_bytes+=int(c.get("/Length",0))
            for _,obj in page.get_images().items():
                if obj.objgen in seen:
                    continue
                seen.add(obj.objgen)
                width,height=int(obj.Width),int(obj.Height)
                if width*height>55_000_000 or min(width,height)<1:
                    raise ValueError("PDF 中图片尺寸超出可处理范围。")
                filters=obj.get("/Filter","Raw")
                name=" + ".join(str(f).lstrip("/").replace("Decode","") for f in
                                (filters if isinstance(filters,pk.Array) else [filters]))
                n=int(obj.get("/Length",0))
                total+=n
                tag=(hashlib.sha256(obj.read_raw_bytes()).digest(),width,height,name)
                if tag in hashes:
                    duplicate+=1
                    possible+=n
                else:
                    if (int(obj.get("/BitsPerComponent",0))==8 and n>=12000 and
                        32000<=width*height<=35000000 and "JPX" not in name and
                        str(obj.get("/ColorSpace")) in ("/DeviceGray","/DeviceRGB") and
                        not any(k in obj for k in ("/SMask","/Mask","/Decode","/ImageMask","/Alternates","/OC"))):
                        possible+=n*(.13 if "DCT" in name else .42)
                    hashes.add(tag)
                images.append(dict(page=index+1,width=width,height=height,format=name,bytes=n))
        return len(pdf.pages),dict(image_count=len(images),image_bytes=total,
            text_bytes=text_bytes,duplicate_count=duplicate,images=images[:150],
            savings_estimate=round(min(possible/src.stat().st_size,.92),3))


def _rewrite(obj, mode, longest, strength=0):
    # Exclude masks, indexed data, ICC profiles, non-default transforms and alpha.
    if (int(obj.get("/BitsPerComponent",0))!=8
            or str(obj.get("/ColorSpace")) not in ("/DeviceGray","/DeviceRGB")
            or any(k in obj for k in ("/SMask","/Mask","/Decode","/ImageMask","/Alternates","/OC"))
            or "JPX" in str(obj.get("/Filter"))):
        return False
    old_len=int(obj.get("/Length",0))
    if old_len<12_000 or obj.Width*obj.Height<32_000 or obj.Width*obj.Height>35_000_000:
        return False
    if mode=="lossless" and ("DCT" in str(obj.get("/Filter")) or obj.Width*obj.Height>12_000_000):
        return False
    pic=pk.PdfImage(obj).as_pil_image()
    if pic.mode not in ("L","RGB"):
        return False
    sample=pic.copy()
    sample.thumbnail((600,600))
    gray=np.asarray(sample.convert("L"))
    black_white=float(np.mean((gray<32)|(gray>224)))>.83
    data=io.BytesIO()
    palette=None
    bits=8
    colors=pic.getcolors(256) if black_white else None
    if colors and len(colors)<=2 and pic.mode=="L" and all(v in (0,255) for _,v in colors):
        payload=zlib.compress(pic.convert("1",dither=Image.Dither.NONE).tobytes(),9)
        bits=1
        codec=pk.Name.FlateDecode
    elif not strength and black_white and (colors or mode!="lossless") and pic.width*pic.height<=12_000_000:
        # Text on a flat background compresses better as palette indices than
        # as JPEG. Retain all antialiasing colours when possible in lossless mode.
        count={"lossless":256,"balanced":64,"strong":24}[mode]
        indexed=pic.convert("RGB").quantize(colors=count,method=Image.Quantize.MEDIANCUT,
                                           dither=Image.Dither.NONE)
        palette=bytes(indexed.getpalette()[:3*count])
        indices=indexed.tobytes()
        payload=zlib.compress(indices,9)
        codec=pk.Name.FlateDecode
        if mode!="lossless":
            # Noisy paper often looks nearly white at thumbnail size but
            # encodes very poorly as indexed colour. Compare both candidates.
            pic.save(data,"JPEG",quality=91 if mode=="balanced" else 82,
                     subsampling=0,optimize=True)
            if data.tell()<len(payload)+len(palette):
                palette,bits=None,8
                payload,codec=data.getvalue(),pk.Name.DCTDecode
    elif mode=="lossless":
        return False
    else:
        dpi=(230 if mode=="balanced" else 165) if black_white else (165 if mode=="balanced" else 112)
        if strength:
            dpi=(220 if black_white else 180)*(1-.76*strength)
        size=max(420 if strength else 700,math.ceil(longest*dpi/72))
        if max(pic.size)>size*1.08:
            pic.thumbnail((size,size),Image.Resampling.LANCZOS)
        quality=(91 if mode=="balanced" else 82) if black_white else (82 if mode=="balanced" else 65)
        if strength:
            quality=round(94-64*strength)
        pic.save(data,"JPEG",quality=quality,subsampling=0 if black_white else 2,optimize=True)
        payload=data.getvalue()
        codec=pk.Name.DCTDecode
    if len(payload)>=old_len*.97:
        return False
    obj.write(payload,filter=codec)
    obj.Width,obj.Height=pic.size
    obj.BitsPerComponent=bits
    if palette is not None:
        obj.ColorSpace=pk.Array([pk.Name.Indexed,pk.Name.DeviceRGB,len(palette)//3-1,pk.String(palette)])
    if "/DecodeParms" in obj:
        del obj["/DecodeParms"]
    return True


def _placements(page):
    """Measure image placement, including rotation and repeated paints."""
    result={}
    stack=[]
    matrix=np.eye(3)
    try:
        for args,op in pk.parse_content_stream(page,operators="q Q cm Do"):
            if str(op)=="q":
                stack.append(matrix)
            elif str(op)=="Q":
                matrix=stack.pop()
            elif str(op)=="cm":
                a,b,c,d,e,f=map(float,args)
                matrix=matrix @ np.array([[a,c,e],[b,d,f],[0,0,1]])
            elif str(op)=="Do":
                key=str(args[0])
                length=max(np.linalg.norm(matrix[:2,:2],axis=0))*float(page.obj.get("/UserUnit",1))
                if math.isfinite(length):
                    result[key]=max(result.get(key,0),length)
    except (IndexError,TypeError,ValueError,RuntimeError,pk.PdfError):
        return {}
    return result


def _optimize(src,target,mode,notify,protected=frozenset(),strength=0):
    changed=set()
    with pk.open(src) as pdf:
        # Duplicate streams may use different colour spaces or decode arrays.
        # Only share objects when all their dictionaries agree.
        resources={}
        sizes={}
        for i,page in enumerate(pdf.pages):
            box=list(map(float,page.cropbox))
            longest=max(abs(box[2]-box[0]),abs(box[3]-box[1]))
            images=list(page.get_images(recursive=False).items())
            placements=_placements(page) if images and mode!="lossless" else {}
            for key,obj in images:
                if len(obj.stream_dict)>16 or any(k in obj for k in ("/SMask","/Mask","/Metadata","/StructParent")):
                    continue
                attrs=tuple(sorted((k,str(v)) for k,v in obj.stream_dict.items() if k!="/Length"))
                tag=(attrs,hashlib.sha256(obj.read_raw_bytes()).digest())
                sizes[tag]=max(sizes.get(tag,0),placements.get(str(key),longest))
                if tag in resources:
                    canonical,indices=resources[tag]
                    indices.add(i)
                    if obj.objgen!=canonical.objgen:
                        page.Resources.XObject[key]=canonical
                else:
                    resources[tag]=(obj,{i})
        for j,(tag,(obj,indices)) in enumerate(resources.items()):
            notify(10+int(43*j/len(resources)),"正在优化图片和页面资源")
            if protected.intersection(indices):
                continue
            try:
                if _rewrite(obj,mode,sizes[tag],strength):
                    changed.update(indices)
            except (ValueError,RuntimeError,NotImplementedError,OSError,pk.PdfError):
                # Leave unsupported encodings untouched.
                continue
        pdf.remove_unreferenced_resources()
        pdf.save(target,compress_streams=True,recompress_flate=True,
                 object_stream_mode=pk.ObjectStreamMode.generate)
    return changed


def _score(a,b):
    # Windowed SSIM and relative edge energy on aligned grayscale images.
    x,y=a.astype("float32"),b.astype("float32")
    def blur(z):
        return cv.GaussianBlur(z,(11,11),1.5)
    mx,my=blur(x),blur(y)
    vx,vy,cov=blur(x*x)-mx*mx,blur(y*y)-my*my,blur(x*y)-mx*my
    s=((2*mx*my+6.5025)*(2*cov+58.5225))/((mx*mx+my*my+6.5025)*(vx+vy+58.5225))
    return float(np.mean(s))


def _ocr_delta(a,b):
    """Compare the same text-rich crop. This is a drift signal, not ground truth."""
    h,w=a.shape
    if min(h,w)<200:
        return 0
    boxes=[(y,x) for y in range(0,max(h-120,1),240) for x in range(0,max(w-200,1),660)]
    edges=cv.Canny(a,80,160)
    y,x=max(boxes,key=lambda p:edges[p[0]:p[0]+320,p[1]:p[1]+900].mean())
    def read(gray):
        crop=gray[y:y+320,x:x+900]
        return "".join(t["text"] for t in recognize_lite(cv.cvtColor(crop,cv.COLOR_GRAY2BGR))).replace(" ","")
    left=read(a)
    if not left:
        return 0
    return Levenshtein.normalized_distance(left,read(b))


def _render(doc,i):
    page=doc[i]
    try:
        text=page.get_textpage()
        content=text.get_text_bounded()
        text.close()
        dims=page.get_size()
        scale=min(2,1700/max(dims))
        bmp=page.render(scale=scale, draw_annots=True)
        pixels=np.asarray(bmp.to_pil().convert("RGB")).copy()
        bmp.close()
        return dims, content, pixels
    finally:
        page.close()


def validate(src,out,mode,changed,notify):
    with pdfium.PdfDocument(src) as before, pdfium.PdfDocument(out) as after:
        if len(before)!=len(after):
            return False,[]
        checks=[]
        passed=True
        for i in range(len(before)):
            notify(55+int(43*i/len(before)),"正在校验第 %s 页文字和清晰度"%(i+1))
            size,txt,im=_render(before,i)
            size2,txt2,im2=_render(after,i)
            if size!=size2 or txt!=txt2 or im.shape!=im2.shape:
                return False,checks
            if np.array_equal(im,im2):
                checks.append({"page":i+1,"ssim":1.,"drift":0.})
                continue
            if mode=="lossless" or i not in changed:
                return False,checks
            a,b=(cv.cvtColor(m,cv.COLOR_RGB2GRAY) for m in (im,im2))
            score=_score(a,b)
            mask=cv.Canny(a,70,140)>0
            edge=float(np.mean(cv.absdiff(a,b)[mask])) if mask.any() else 0.
            delta=_ocr_delta(a,b) if len(txt.strip())<100 and mask.mean()>.007 else 0.
            checks.append(dict(page=i+1,ssim=round(score,5),edge_error=round(edge,2),drift=round(delta,4)))
            min_score,max_edge,max_delta={"balanced":(.958,17,.01),"strong":(.91,29,.03),
                                          "target":(.75,62,.12)}[mode]
            if score<min_score or edge>max_edge or delta>max_delta:
                checks[-1]["restore"]=True
                passed=False
        return passed,checks


def _standard(src:Path,dst:Path,mode:str,notify):
    modes=["strong","balanced","lossless"]
    warnings=[]
    with pk.open(src) as pdf:
        if any(obj.get("/ByteRange") is not None for obj in pdf.objects if isinstance(obj,pk.Dictionary)):
            shutil.copyfile(src,dst)
            return ["检测到数字签名，已保留原件以避免签名失效。"],{"mode":"original","checks":[]}
        count=len(pdf.pages)
    for level in modes[modes.index(mode):]:
        changed=_optimize(src,dst,level,notify)
        if dst.stat().st_size>=src.stat().st_size:
            continue
        ok,checks=validate(src,dst,level,changed,notify)
        # A single faint stamp or difficult scan should not negate the gains
        # from unrelated pages. Protect every use of a shared image and
        # validate the reconstructed document as a whole.
        protected={c["page"]-1 for c in checks if c.get("restore")}
        if protected and changed-protected:
            changed=_optimize(src,dst,level,notify,protected)
            if dst.stat().st_size>=src.stat().st_size:
                continue
            ok,checks=validate(src,dst,level,changed,notify)
            if ok:
                warnings.append("已还原未通过清晰度检查的页面，仅压缩其他合格区域。")
        if ok:
            unchanged=[str(i+1) for i in range(count) if i not in changed]
            if unchanged and level!="lossless":
                warnings.append("第 "+"、".join(unchanged[:12])+(" 等" if len(unchanged)>12 else "")+" 页仅作结构优化，已保留原始图像。")
            return warnings,{"mode":level,"checks":checks}
        warnings.append("检测到页面清晰度或内容变化，已降低压缩强度。")
    shutil.copyfile(src,dst)
    warnings.append("没有找到更小且通过质量检查的版本，已保留原文件。")
    return warnings,{"mode":"original","checks":[]}


def compress(src:Path,dst:Path,mode:str,notify=lambda *args:None,target_bytes=None):
    """Default download is always the quality-preserving result."""
    if target_bytes is None:
        return _standard(src,dst,mode,notify)
    if target_bytes<1:
        raise ValueError("目标大小必须为正数")
    if src.stat().st_size<=target_bytes:
        shutil.copyfile(src,dst)
        return ["原文件已满足大小要求，未重新编码。"],dict(
            mode="original",checks=[],target_bytes=target_bytes,target_met=True)
    warnings,meta=_standard(src,dst,mode,lambda n,s:notify(n//3,s))
    meta.update(target_bytes=target_bytes,target_met=dst.stat().st_size<=target_bytes)
    if meta['target_met']:
        return warnings,meta
    if any("数字签名" in w for w in warnings):
        return warnings+["为保留数字签名，未达到指定大小。"],meta
    # Rebuild every candidate from the source to avoid cumulative JPEG damage.
    # Test more than one encoding even if JPEG size is not monotone.
    best=dst.stat().st_size
    target=dst.with_name("target.pdf")
    if target in (src,dst):
        raise ValueError("源文件、高清版和目标版不能使用同一路径。")
    with TemporaryDirectory(dir=dst.parent,prefix="compress-") as tmp:
        trial=Path(tmp)/"candidate.pdf"
        low,high=0.,1.
        tried=set()
        for step in range(7):
            factor=0 if step==0 else (low+high)/2
            if step==1:
                factor=1.
            notify(35+step*9,f"正在匹配指定大小，候选 {step+1}/7")
            changed=_optimize(src,trial,"strong",lambda *_:notify(35+step*9,"正在优化图像"),strength=factor)
            size=trial.stat().st_size
            if size>target_bytes:
                if step==1:
                    # Palette text and very small files can defy JPEG size order.
                    low=.5
                elif step:
                    low=factor
                continue
            if step:
                high=factor
            digest=hashlib.sha256(trial.read_bytes()).digest()
            if digest in tried:
                continue
            tried.add(digest)
            ok,checks=validate(src,trial,"target",changed,lambda *_:notify(40+step*9,"正在核对目标版内容"))
            if ok:
                shutil.copyfile(trial,target)
                meta.update(target_met=True,target_version=dict(size=size,checks=checks))
                if not factor:
                    break
        if meta['target_met']:
            affected=[str(c['page']) for c in meta['target_version']['checks'] if c['ssim']<.958 or c.get('edge_error',0)>17 or c['drift']>.01]
            if affected:
                warnings.append("目标大小版第 "+"、".join(affected[:12])+" 页细节可能损失，请放大核对。")
        else:
            warnings.append(f"未达到目标大小，当前合格版本为 {best:,} 字节。")
    return warnings,meta
