"""Page-local, reversible geometry and OCR. Images stay on the host."""
import atexit
import base64
import functools
import json
import logging
import os
from pathlib import Path
import re
import select
import subprocess
import threading

import cv2 as cv
import numpy as np
from rapidfuzz.fuzz import ratio
from .direction import orientation

ROOT = Path(__file__).resolve().parents[1]
cv.setNumThreads(2)
log = logging.getLogger(__name__)


class LocalPaddle:
    """Use a separate interpreter for Paddle's binary and numpy dependencies."""
    proc = None
    lock = threading.RLock()

    def call(self, op, image):
        with self.lock:
            py = ROOT/".runtime/pp/bin/python"
            if not py.exists() or os.getenv("SCANSTAR_ENGINE")=="onnx":
                raise RuntimeError("Paddle runtime unavailable")
            if self.proc is None or self.proc.poll() is not None:
                self.proc = subprocess.Popen([str(py),"-u",str(ROOT/"scanstar/paddle_worker.py")],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            proc = self.proc
            data = cv.imencode(".png", image, [cv.IMWRITE_PNG_COMPRESSION,1])[1]
            proc.stdin.write(f"{op} {data.nbytes}\n".encode())
            proc.stdin.write(data)
            proc.stdin.flush()
            if not select.select([proc.stdout],[],[],150)[0]:
                self.stop()
                raise TimeoutError(op)
            obj = json.loads(proc.stdout.readline())
            if "error" in obj:
                raise RuntimeError(obj["error"])
            return obj["data"]

    def stop(self):
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.stdin.close()
                try:
                    self.proc.wait(3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
            self.proc = None

paddle = LocalPaddle()
atexit.register(paddle.stop)


def _rotate(bgr, k):
    h,w=bgr.shape[:2]
    return np.ascontiguousarray(np.rot90(bgr,k)),np.array([
        [[1,0,0],[0,1,0],[0,0,1]], [[0,1,0],[-1,0,w],[0,0,1]],
        [[-1,0,w],[0,-1,h],[0,0,1]],[[0,-1,h],[1,0,0],[0,0,1]]][k],np.float64)


def prefer_original(img):
    """Compare upright and inverted reading evidence on the same PDF thumbnail."""
    h,w=img.shape[:2]
    factor=min(1.,1750/max(h,w))
    thumb=cv.resize(img,None,fx=factor,fy=factor,interpolation=cv.INTER_AREA)
    def score(im):
        return sum(min(len(row["text"].strip()),36)*max(0.,row["confidence"]-.64)
                   for row in recognize_lite(im) if len(row["text"].strip())>=2)
    upright=score(thumb)
    inverted=score(cv.rotate(thumb,cv.ROTATE_180))
    return upright>inverted*1.10 or max(upright,inverted)<2


def reading_score(rows):
    """Count confident word evidence, discounting auto-turned vertical crops."""
    score=0.
    for row in rows:
        n=sum(c.isalnum() for c in row["text"])
        if n<2:
            continue
        l,t,r,b=row["bbox"]
        weight=.1 if b-t>1.5*(r-l) else 1.
        score+=weight*min(n,36)*max(0.,row["confidence"]-.62)
    return score


def suppress_bleed(img,rows):
    """Remove faint, unreliable fragments only with clear local print as reference."""
    def suspect(row):
        text=row["text"].strip()
        return row["confidence"]<.25 and len(text)<=3 and not text.isnumeric()

    if not any(map(suspect,rows)):
        return rows
    def contrast(row):
        x,y,r,b=map(int,row["bbox"])
        patch=img[max(0,y):b,max(0,x):r]
        if not patch.size:
            return 0.
        gray=cv.cvtColor(patch,cv.COLOR_BGR2GRAY)
        low,high=np.percentile(gray,(3,85))
        return high-low
    reference=[contrast(row) for row in rows if row["confidence"]>=.9 and len(row["text"])>=4]
    if len(reference)<6:
        return rows
    cutoff=min(50.,np.median(reference)*.4)
    return [row for row in rows if not suspect(row) or contrast(row)>=cutoff]


def photo_probe(raw,angle):
    # RapidOCR can read a sideways line by turning its crop. Check the
    # orientation of the boxes too, or columns can be mistaken for rows.
    scale=min(1.,1350/max(raw.shape[:2]))
    thumb=cv.resize(raw,None,fx=scale,fy=scale,interpolation=cv.INTER_AREA)
    scores={}
    best=None
    for candidate in dict.fromkeys((angle,(angle+180)%360,0,180,90,270)):
        view=np.ascontiguousarray(np.rot90(thumb,candidate//90))
        rows=recognize_lite(view)
        score=reading_score(rows)
        scores[candidate]=score
        if best is None or score>best[0]:
            best=(score,candidate,rows,view.shape[:2])
        if len(scores)>=2 and best[0]>=max(5.,len(best[2])*.55):
            break
    if best[0]<max(3.,scores[angle]*1.35) and best[1]!=angle:
        return None
    return best if best[0]>=3. else None


def perspective(bgr):
    h,w=bgr.shape[:2]
    scale=min(900/max(w,h),1.)
    gray=cv.cvtColor(cv.resize(bgr,None,fx=scale,fy=scale),cv.COLOR_BGR2GRAY)
    edges=cv.dilate(cv.Canny(cv.GaussianBlur(gray,(5,5),0),40,130),None)
    contours,_=cv.findContours(edges,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
    for item in sorted(contours,key=cv.contourArea,reverse=True)[:3]:
        if cv.contourArea(item)<gray.size*.48:
            break
        points=cv.approxPolyDP(item,.02*cv.arcLength(item,True),True)
        if len(points)!=4 or not cv.isContourConvex(points):
            continue
        pts=points.reshape(-1,2).astype(np.float32)/scale
        d=np.diff(pts,axis=1)
        quad=pts[[pts.sum(1).argmin(),d.argmin(),pts.sum(1).argmax(),d.argmax()]]
        if len(np.unique(quad,axis=0))!=4:
            continue
        a,b,c,e=quad
        nw=int(max(np.linalg.norm(b-a),np.linalg.norm(c-e)))
        nh=int(max(np.linalg.norm(c-b),np.linalg.norm(e-a)))
        if min(nw,nh)<100 or nw*nh<.58*w*h:
            continue
        dst=np.float32([[0,0],[nw,0],[nw,nh],[0,nh]])
        # The detected quadrilateral may be a form border. Leave room for
        # curved outer rulings and text close to the edge of the form.
        pad=round(min(nw,nh)*.025)
        tr=cv.getPerspectiveTransform(quad,dst+pad)
        return cv.warpPerspective(bgr,tr,(nw+2*pad,nh+2*pad),borderValue=(255,)*3),tr
    return bgr,np.eye(3)


def correct_skew(img):
    h,w=img.shape[:2]
    scale=min(1200/max(h,w),1)
    gray=cv.cvtColor(cv.resize(img,None,fx=scale,fy=scale),cv.COLOR_BGR2GRAY)
    lines=cv.HoughLinesP(cv.Canny(gray,50,150),1,np.pi/720,60,
                         minLineLength=max(50,int(w*scale*.10)),maxLineGap=16)
    if lines is not None:
        angles=[np.rad2deg(np.arctan2(y2-y,x2-x)) for x,y,x2,y2 in lines.reshape(-1,4)]
        angles=[a for a in angles if abs(a)<12]
        if len(angles)>=4 and .55<abs(np.median(angles)) and np.std(angles)<2:
            mat=cv.getRotationMatrix2D((w/2,h/2),float(np.median(angles)),1.)
            return cv.warpAffine(img,mat,(w,h),borderValue=(255,)*3),np.vstack([mat,[0,0,1]])
    return img,np.eye(3)


def improve(img):
    gray=cv.cvtColor(img,cv.COLOR_BGR2GRAY)
    tile=cv.resize(gray,(80,80),interpolation=cv.INTER_AREA)
    bg=cv.morphologyEx(tile,cv.MORPH_CLOSE,cv.getStructuringElement(cv.MORPH_RECT,(9,9)))
    if bg.std()>15 or bg.mean()<180:
        uneven=cv.divide(gray,np.maximum(cv.resize(bg,gray.shape[::-1]),30),scale=244)
        gray=cv.addWeighted(gray,.24,uneven,.76,0)
        if np.median(cv.absdiff(gray,cv.medianBlur(gray,3)))>4:
            gray=cv.bilateralFilter(gray,5,24,24)
        return cv.cvtColor(gray,cv.COLOR_GRAY2BGR)
    return img


@functools.lru_cache(2)
def lite(detail=False):
    from rapidocr import RapidOCR
    import rapidocr
    models=Path(rapidocr.__file__).parent/"models"
    files={"Det.model_path":"ch_PP-OCRv4_det_infer.onnx",
           "Rec.model_path":"ch_PP-OCRv4_rec_infer.onnx",
           "Cls.model_path":"ch_ppocr_mobile_v2.0_cls_infer.onnx"}
    if any(not (models/v).is_file() for v in files.values()):
        raise RuntimeError("轻量识别模型缺失，请运行安装程序修复。")
    # Supplying a local display font prevents the result formatter from
    # requesting a remote font during a first offline inference.
    font=next((str(f) for f in (Path("/System/Library/Fonts/STHeiti Light.ttc"),
              Path("/mnt/c/Windows/Fonts/msyh.ttc"),
              Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),models/"FZYTK.TTF") if f.is_file()),None)
    if not font:
        raise RuntimeError("缺少本地识别字体，请重新运行安装程序。")
    options={"Global.max_side_len":2020, "Det.limit_side_len":2700,
             "Det.limit_type":"max","Det.use_dilation":False,"Det.unclip_ratio":1.55} if detail else {}
    options.update({k:str(models/v) for k,v in files.items()})
    return RapidOCR(params={**options,"EngineConfig.onnxruntime.intra_op_num_threads":3,
                            "EngineConfig.onnxruntime.inter_op_num_threads":1,
                            "Global.font_path":font,
                            "Global.use_cls":False})


def recognize_lite(bgr):
    # RapidOCR caches call options. A previous line crop disabled detection.
    res=lite()(bgr,use_det=True,use_cls=False,use_rec=True)
    if res.txts is None:
        return []
    return [dict(text=t,confidence=float(s),bbox=np.r_[p.min(0),p.max(0)].astype(int).tolist())
            for t,s,p in zip(res.txts,res.scores,res.boxes)]


def remap(rows, inverse, w,h):
    for row in rows:
        x,y,r,b=row["bbox"]
        pts=np.float32([[[x,y],[r,y],[r,b],[x,b]]])
        pts=cv.perspectiveTransform(pts,inverse)[0]
        row["bbox"]=np.clip(np.r_[pts.min(0),pts.max(0)],0,[w,h,w,h]).round(2).tolist()
    return rows


def curved_document(field):
    """Estimate curvature separately from a simple projective slant."""
    h,w=field.shape[:2]
    plane=np.mgrid[:h,:w][::-1].transpose(1,2,0)/np.array([w-1,h-1])
    xy=(field.astype(np.float64)+1)/2
    affine=cv.findHomography(plane.reshape(-1,2),xy.reshape(-1,2))[0]
    if affine is None:
        return False
    area=cv.contourArea(np.float32(xy[[0,0,-1,-1],[0,-1,-1,0]]))
    error=np.linalg.norm(xy-cv.perspectiveTransform(plane,affine),axis=2)
    # Flatten only if the mean displacement exceeds 4 pixels per 1000.
    return .35<area<1.05 and .004<error.mean()<.06


def fine_lines(img):
    # Use a tighter DB detection mask on curved print. Dilation tends to
    # connect adjacent lines in small fonts. Keep the main recognizer intact.
    result=lite(True)(img,use_det=True,use_cls=False,use_rec=True)
    if not result.txts:
        return []
    return [dict(text=t,confidence=float(s),bbox=np.r_[p.min(0),p.max(0)].astype(int).tolist())
            for t,s,p in zip(result.txts,result.scores,result.boxes) if t.strip()]


def remap_grid(rows, field, width, height):
    """Map OCR bounds through the bilinear UVDoc grid, including curved edges."""
    gh,gw=field.shape[:2]
    size=np.array([width-1,height-1],np.float32)
    scale=np.array([gw-1,gh-1],np.float32)/size
    for row in rows:
        a,b,c,d=row["bbox"]
        sx,sy,u,v=np.array([a,b,c,d])*np.tile(scale,2)
        gx,gy=np.meshgrid(np.r_[sx,np.arange(np.ceil(sx),u),u],
                          np.r_[sy,np.arange(np.ceil(sy),v),v])
        gx,gy=np.clip(gx,0,gw-1), np.clip(gy,0,gh-1)
        x,y=np.minimum(gx.astype(int),gw-2),np.minimum(gy.astype(int),gh-2)
        dx,dy=(gx-x)[...,None],(gy-y)[...,None]
        pts=((1-dx)*((1-dy)*field[y,x]+dy*field[y+1,x])
              +dx*((1-dy)*field[y,x+1]+dy*field[y+1,x+1]))
        pts=np.clip((pts.reshape(-1,2)+1)*.5,0,1)*size
        row["bbox"]=np.r_[pts.min(0),pts.max(0)].round(2).tolist()
    return rows


def recover_lines(img,rows,thorough):
    """Look for missing lines independently of first-pass confidence, in source pixels."""
    h,w=img.shape[:2]
    initial=len(rows)
    if min(h,w)<100:
        return 0
    if not thorough:
        small=rows and max(h,w)>1800 and np.median([b['bbox'][3]-b['bbox'][1] for b in rows])<max(h,w)*.009
        if (rows and not small) or (not rows and img.std()<5):
            return 0
    ny=min(4,max(1,(h+1199)//1200))
    nx=min(3,max(1,(w+1499)//1500))
    for iy in range(ny):
        for ix in range(nx):
            x=max(0,w*ix//nx-100)
            y=max(0,h*iy//ny-65)
            right=min(w,w*(ix+1)//nx+100)
            bottom=min(h,h*(iy+1)//ny+65)
            scale=min(2.,1950/max(right-x,bottom-y))
            part=cv.resize(img[y:bottom,x:right],None,fx=scale,fy=scale,interpolation=cv.INTER_CUBIC)
            for candidate in fine_lines(part):
                l,t,r,b=candidate['bbox']
                if (x and l<4) or (y and t<4) or (right<w and r>part.shape[1]-4) or (bottom<h and b>part.shape[0]-4):
                    continue
                l,t,r,b=l/scale+x,t/scale+y,r/scale+x,b/scale+y
                area=(r-l)*(b-t)
                if area<10:
                    continue
                for other in rows:
                    a,c,d,e=other['bbox']
                    overlap=max(0,min(r,d)-max(l,a))*max(0,min(b,e)-max(t,c))
                    if overlap<.4*min(area,(d-a)*(e-c)):
                        continue
                    if (thorough and overlap>.72*max(area,(d-a)*(e-c))
                            and other['text']!=candidate['text'] and candidate['confidence']>.85
                            and other['confidence']<.92):
                        other['candidates']=list(dict.fromkeys([other['text'],candidate['text']]))
                    break
                else:
                    if candidate['confidence']>=(.86 if thorough else .93) and len(candidate['text'].strip())>=2:
                        rows.append({**candidate,'bbox':[l,t,r,b]})
    return len(rows)-initial


class Reader:
    def __init__(self,rotation=None,*,photo=False,unwarp=False,enhance=True,retry=True,ocr_mode="smart"):
        self.mode=ocr_mode
        self.rotation=rotation
        self.photo=photo
        self.unwarp=unwarp
        self.enhance=enhance
        self.retry=retry
        self.warnings=[]
        self.stats=[]
        self._key=None

    def warn(self,s):
        if s not in self.warnings:
            self.warnings.append(s)

    def prepare(self,image):
        if image is self._key:
            return self._prepared
        raw=cv.cvtColor(np.asarray(image.convert("RGB")),cv.COLOR_RGB2BGR)
        self._key=None
        self._probe=None
        self._checked=False
        h,w=raw.shape[:2]
        if self.rotation is not None:
            angle,prob=(-self.rotation)%360,1.
        else:
            angle,prob=orientation(raw)
            if angle==180 and not self.photo and self.mode!="fast" and min(h,w)>480:
                try:
                    if prefer_original(raw):
                        angle=0
                        self.warn("倒置判断与文字复核不一致，已保留原页方向，请核对。")
                except Exception:
                    log.exception("Orientation comparison unavailable")
            if self.photo and min(h,w)>=320 and (angle or prob<.8):
                self._checked=True
                try:
                    self._probe=photo_probe(raw,angle)
                except Exception:
                    log.exception("Photo direction check failed")
                if self._probe and self._probe[1]!=angle:
                    angle,prob=self._probe[1],0.
                    self.warn("方向模型与文字识别结果不一致，已按可读文字校正方向，请核对。")
            if prob<.65 and not self._probe:
                self.warn("方向判断置信度较低，已采用模型首选方向。请核对并按需手动旋转。")
        aligned,mat=_rotate(raw,angle//90)
        self._field=None
        if self.unwarp or (self.mode!="fast" and self.photo and self.enhance and min(aligned.shape[:2])>=480):
            try:
                # Only the small mesh crosses the process boundary.
                thumb=cv.resize(aligned,(896,896))
                field=np.asarray(paddle.call("grid",thumb),dtype=np.float32)
                if field.shape!=(45,31,2) or not np.isfinite(field).all():
                    raise ValueError("Invalid UVDoc grid")
                if self.unwarp or curved_document(field):
                    # Use UVDoc's full-resolution native resampler for small
                    # print and retain the mesh for localization.
                    encoded=paddle.call("unwarp",aligned)
                    flat=cv.imdecode(np.frombuffer(base64.b64decode(encoded),np.uint8),cv.IMREAD_COLOR)
                    aligned=flat if flat.shape==aligned.shape else cv.resize(flat,aligned.shape[1::-1])
                    self._field=field
            except Exception:
                if self.unwarp:
                    log.exception("UVDoc")
                    self.warn("书页展平不可用，已保留平面校正结果。")
        if self._field is None:
            if self.photo and self.enhance:
                aligned,p=perspective(aligned)
                mat=p@mat
            if self.enhance:
                aligned,p=correct_skew(aligned)
                mat=p@mat
            enhanced=improve(aligned) if self.enhance else aligned
        else:
            enhanced=aligned
        self.stats.append({"rotation":angle,"confidence":round(prob,4),
                           "enhanced":enhanced is not aligned or self._field is not None,
                           "unwarped":self._field is not None})
        self._key=image
        self._prepared=aligned,enhanced,np.linalg.inv(mat),angle
        return self._prepared

    def _original(self,rows,img,inverse,image):
        if self._field is not None:
            remap_grid(rows,self._field,img.shape[1],img.shape[0])
        return remap(rows,inverse,*image.size)

    def read(self,image,*,project=True):
        aligned,img,inverse,angle=self.prepare(image)
        rows=[]
        engine="PaddleOCR v5"
        if self.mode=="fast":
            rows=recognize_lite(img)
            engine="RapidOCR"
        elif self._field is not None and self.photo:
            try:
                rows=fine_lines(img)
                engine="RapidOCR detail"
            except Exception:
                log.exception("Curved text pass")
        if not rows and self.mode!="fast":
            try:
                rows=paddle.call("ocr",img)
                engine="PaddleOCR v5"
            except Exception:
                self.warn("已切换到本地 PP-OCRv4 轻量识别。")
                rows=recognize_lite(img)
                engine="RapidOCR"
        # A confident direction prediction can also be wrong. Recheck the
        # unprocessed photo before spending time on tiled detail recovery.
        if self.photo and min(image.size)>=320 and reading_score(rows)<max(2.,len(rows)*.18):
            raw=cv.cvtColor(np.asarray(image.convert("RGB")),cv.COLOR_RGB2BGR)
            try:
                if not self._checked and self.rotation is None:
                    self._probe=photo_probe(raw,angle)
                    self._checked=True
                if self.rotation is not None and self.enhance:
                    plain,_=_rotate(raw,angle//90)
                    plain_rows=recognize_lite(plain)
                    self._probe=(reading_score(plain_rows),angle,plain_rows,plain.shape[:2])
            except Exception:
                log.exception("Photo recovery unavailable")
            if self._probe and self._probe[0]>=max(3.,2*reading_score(rows)):
                _,angle,source,(h,w)=self._probe
                aligned,mat=_rotate(raw,angle//90)
                img=aligned
                inverse=np.linalg.inv(mat)
                rows=[dict(row,bbox=np.rint(np.array(row["bbox"])*
                      np.tile([img.shape[1]/w,img.shape[0]/h],2)).astype(int).tolist())
                      for row in source]
                self._field=None
                self._prepared=aligned,img,inverse,angle
                self.stats[-1].update(rotation=angle,confidence=0.,enhanced=False,unwarped=False)
                engine="RapidOCR"
                self.warn("首轮识别可读文字过少，已用原图重新提取，请核对方向和文字。")
        self.stats[-1]["engine"]=engine
        if self.retry and self.mode!="fast":
            try:
                self.stats[-1]["recovered_lines"]=recover_lines(img,rows,self.mode=="accurate")
            except Exception:
                log.exception("Detail OCR failed")
                self.warn("局部补识不可用，已保留首轮结果。")
            self._second_pass(aligned,rows)
        if self.photo:
            filtered=suppress_bleed(aligned,rows)
            if len(filtered)<len(rows):
                self.warn(f"已略过 {len(rows)-len(filtered)} 处疑似透印的浅色片段，请对照原图核对。")
            rows=filtered
        if self.photo and len(rows)>=6 and reading_score(rows)<1.:
            self.warn("识别结果以单字或符号为主，可能存在方向或清晰度问题。请对照原图，必要时旋转后重新识别。")
        for row in rows:
            row["rotation"]=angle if project else 0
            row.setdefault("candidates",[])
        return self._original(rows,img,inverse,image) if project else rows

    def _second_pass(self,img,rows):
        uncertain=sorted((r for r in rows if r["confidence"]<.89),key=lambda r:r["confidence"])
        for row in uncertain[:48 if self.mode=="accurate" else 12]:
            x,y,r,b=map(int,row["bbox"])
            crop=img[max(0,y-3):b+3,max(0,x-4):r+4]
            if not crop.size or b-y<4:
                continue
            scale=min(2.4,64/max(1,b-y),1600/max(1,r-x))
            large=cv.resize(crop,None,fx=scale,fy=scale,interpolation=cv.INTER_CUBIC)
            alt=cv.createCLAHE(1.7,(4,4)).apply(cv.cvtColor(large,cv.COLOR_BGR2GRAY))
            candidates=[(row["text"],row["confidence"])]
            for v in [crop,large,cv.cvtColor(alt,cv.COLOR_GRAY2BGR)]:
                out=lite()(v,use_det=False,use_cls=False,use_rec=True)
                if out.txts and out.txts[0].strip():
                    candidates.append((out.txts[0],float(out.scores[0])))
            options=list(dict.fromkeys([t for t,s in candidates]+row.get("candidates",[])))
            row["candidates"]=options
            best,score=max(candidates,key=lambda c:c[1]+.07*np.mean([ratio(c[0],u)/100 for u,s in candidates]))
            if best!=row["text"] and score>row["confidence"]+.045 and not any(re.search(r"\d",t) for t in options):
                row.update(text=best,confidence=score)
            if len(options)>1:
                row["confidence"]=min(row["confidence"],.84)

    def structure(self,image,*,project=True):
        if self.mode=="fast":
            return []
        _,img,inverse,angle=self.prepare(image)
        try:
            items=paddle.call("photo_layout" if self.photo else "layout",img)
        except Exception:
            log.exception("layout")
            self.warn("复杂版面分析不可用，已使用文本和几何结构。")
            return []
        return self._original(items,img,inverse,image) if project else items
