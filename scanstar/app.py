"""Local ScanStar API. One PDF worker per server, with isolated expiring jobs."""
import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager,suppress
from dataclasses import dataclass,field
import io
import fcntl
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI,UploadFile,HTTPException,Request,Form
from fastapi.responses import FileResponse,Response,JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
import qrcode

from . import engine
from .cleanup import purge, sweep
from .contracts import Health, TaskView
from .vision import ROOT,paddle

PREFIX="/api/v1"
STORE=ROOT/".tasks"
MAX_SIZE=100*1024*1024
TTL=3600
log=logging.getLogger(__name__)
jobs={}
pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="documents")


class Cancelled(Exception):
    pass


@dataclass
class Job:
    id:str
    owner:str
    kind:str
    filename:str
    src:Path
    mode:str
    unwarp:bool
    ocr_mode:str="smart"
    target_bytes:int|None=None
    status:str="queued"
    message:str="任务已排队"
    progress:int=0
    page_count:int=0
    pages:list=field(default_factory=list)
    warnings:list=field(default_factory=list)
    analysis:dict|None=None
    result:dict|None=None
    target:Path|None=None
    error:str|None=None
    recoverable:bool=False
    cancelled:bool=False
    future:Future|None=field(default=None,repr=False)
    started:float=field(default_factory=time.monotonic)
    ended:float=0.
    modified:float=field(default_factory=time.monotonic)

    @property
    def work(self):
        return self.src.parent

    def update(self,progress,msg):
        if self.cancelled:
            raise Cancelled()
        self.progress=max(self.progress,progress)
        self.message=msg

    def invalidate(self):
        self.result=self.target=None
        self.warnings=[]

    def finish_file(self,path,preview,meta=None):
        self.target=path
        size=path.stat().st_size
        self.result=dict(format=path.suffix[1:],preview=preview,size=size,
                         ratio=max(0,1-size/self.src.stat().st_size) if self.kind=="compress" else 0,
                         **(meta or {}))

    def view(self):
        message=self.message
        if self.status=="queued":
            ahead=sum(j.status in ("queued","running") and j.started<self.started for j in jobs.values())
            if ahead:
                message=f"任务已排队，前方还有 {ahead} 个任务"
        return dict(id=self.id,filename=self.filename,size=self.src.stat().st_size,
                    kind=self.kind,ocr_mode=self.ocr_mode,status=self.status,progress=self.progress,message=message,
                    page_count=self.page_count,analysis=self.analysis,warnings=list(dict.fromkeys(self.warnings)),
                    pages=[engine.visible(p) for p in self.pages] if self.status=="done" or self.recoverable else [],
                    recoverable=self.recoverable,
                    elapsed=round((self.ended or time.monotonic())-self.started,2),
                    **({"error":self.error} if self.error else {}),
                    **({"result":self.result} if self.result and self.status=="done" else {}))

    def run(self,action,data):
        self.status="running"
        # Export and re-OCR may fail even when a user already corrected the page.
        # The exporter reads existing blocks, re-OCR replaces only the selected page.
        previous = list(self.pages) if action in ("reprocess","export") else None
        try:
            self.update(1,"准备处理文档")
            engine.process(self,action,data)
            self.update(100,"处理完成")
        except Cancelled:
            pass
        except engine.InputError as exc:
            self.error=str(exc)
        except Exception:
            log.exception("Job failed (%s)",action)
            self.error="文件处理失败，请确认文件完整，或重新上传较小的文档。"
        finally:
            self.ended=self.modified=time.monotonic()
            if self.error and previous:
                self.pages=previous
                self.invalidate()
                self.recoverable=True
                self.error+=" 已保留校对内容，可重试或导出其他格式。"
            if self.error:
                self.message=self.error
            self.status="failed" if self.error else "done"
            if self.cancelled:
                purge(STORE,self.work)

    def submit(self,action="process",data=None):
        self.recoverable=False
        self.status,self.message,self.error="queued","任务已排队",None
        self.progress,self.ended,self.started=0,0,time.monotonic()
        self.future=pool.submit(self.run,action,data or {})
        return self.view()


def discard(job):
    jobs.pop(job.id,None)
    job.cancelled=True
    if (job.future and job.future.cancel()) or job.status not in ("queued","running"):
        purge(STORE,job.work)


async def reap():
    while True:
        await asyncio.sleep(30)
        for job in list(jobs.values()):
            if job.status in ("done","failed") and time.monotonic()-job.modified>TTL:
                discard(job)


@asynccontextmanager
async def lifespan(app):
    STORE.mkdir(exist_ok=True,mode=0o700)
    # A second launch must never invalidate the first server's live files.
    lock=(STORE/".service.lock").open("a")
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError as exc:
        lock.close()
        raise RuntimeError("此项目已有 ScanStar 实例运行。") from exc
    try:
        sweep(STORE)
        # A separate session survives terminal closure and abrupt server exits.
        guard=subprocess.Popen(
            [sys.executable,"-I",str(Path(__file__).with_name("cleanup.py")),str(STORE),str(lock.fileno())],
            pass_fds=(lock.fileno(),),stdin=subprocess.PIPE,start_new_session=True)
        try:
            timer=asyncio.create_task(reap())
            try:
                yield
            finally:
                timer.cancel()
                with suppress(asyncio.CancelledError):
                    await timer
                for job in list(jobs.values()):
                    discard(job)
                # Drain active writes before releasing the service lock.
                await asyncio.wrap_future(pool.submit(paddle.stop))
        finally:
            guard.stdin.close()
            if await asyncio.to_thread(guard.wait):
                log.warning("Cleanup helper exited unexpectedly")
                sweep(STORE)
    finally:
        lock.close()


app=FastAPI(title="ScanStar 文档服务",version="1.0",lifespan=lifespan,
            docs_url=None,redoc_url=None)


@app.get("/docs",include_in_schema=False)
async def local_docs():
    from fastapi.responses import HTMLResponse
    from html import escape
    rows = "".join(
        f"<tr><td>{verb.upper()}</td><td><code>{escape(path)}</code></td><td>{escape(detail.get('summary',''))}</td></tr>"
        for path,methods in app.openapi()["paths"].items() for verb,detail in methods.items()
    )
    return HTMLResponse('<!doctype html><meta charset="utf-8"><title>ScanStar 本地接口</title>'
                        '<style>body{font:16px system-ui;margin:4%}td{padding:10px;border-bottom:1px solid #ddd}</style>'
                        '<h1>ScanStar 本地接口</h1><a href="/openapi.json">OpenAPI JSON</a><table>'+rows+'</table>')


@app.middleware("http")
async def session(request:Request,call_next):
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin=request.headers.get("origin")
        if origin and urlsplit(origin).netloc!=request.headers.get("host"):
            return JSONResponse({"detail":"仅允许同源请求。"},403)
        size=request.headers.get("content-length","0")
        if not size.isdigit() or int(size)>MAX_SIZE+1024*1024:
            return JSONResponse({"detail":"文件不得超过 100 MiB。"},413)
    old=request.cookies.get("scanstar","")
    token=old if re.fullmatch(r"[0-9a-f]{64}",old) else secrets.token_hex(32)
    request.state.owner=token
    response=await call_next(request)
    if not old or token!=old:
        response.set_cookie("scanstar",token,httponly=True,samesite="strict",secure=request.url.scheme=="https")
    if request.url.path.startswith(PREFIX):
        response.headers["Cache-Control"]="private, no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
    return response


def locate(request,id,ready=False):
    job=jobs.get(id)
    if job is None or not secrets.compare_digest(job.owner,request.state.owner):
        raise HTTPException(404,"任务不存在或已过期。")
    if ready and job.status!="done" and not job.recoverable:
        raise HTTPException(409,"请等待当前操作完成。")
    return job


def uploader(kind):
    async def create(request:Request,file:UploadFile,mode:Literal["lossless","balanced","strong"]=Form("balanced"),
                     unwarp:bool=Form(False),ocr_mode:Literal["fast","smart","accurate"]=Form("smart"),
                     target_bytes:int|None=Form(None,ge=1,le=MAX_SIZE)):
        if target_bytes is not None and kind!="compress":
            raise HTTPException(422,"仅压缩 PDF 支持指定大小。")
        suffix=Path(file.filename or "").suffix.lower()
        if suffix not in ((".pdf",".jpg",".jpeg",".png") if kind in ("ocr","analyze") else (".pdf",)):
            raise HTTPException(415,"请选择 PDF 文件，OCR 还支持 JPG 和 PNG 图片。")
        if len(jobs)>=128 or sum(j.owner==request.state.owner and j.status in ("running","queued") for j in jobs.values())>=5:
            raise HTTPException(429,"待处理任务较多，请稍后重试。")
        uid=secrets.token_hex(16)
        work=STORE/uid
        work.mkdir(mode=0o700)
        src=work/("input"+suffix)
        try:
            with src.open("xb") as out:
                while chunk:=await file.read(1024*1024):
                    if out.tell()+len(chunk)>MAX_SIZE:
                        raise HTTPException(413,"文件不得超过 100 MiB。")
                    out.write(chunk)
            if not src.stat().st_size:
                raise HTTPException(422,"文件为空。")
            name=re.sub(r"[\x00-\x1f\\/]+","_",file.filename)[:180]
            job=Job(uid,request.state.owner,kind,name,src,mode,unwarp,ocr_mode,target_bytes)
            jobs[uid]=job
            return job.submit()
        except BaseException:
            purge(STORE,work)
            raise
        finally:
            await file.close()
    return create


view_response=dict(response_model=TaskView,response_model_exclude_unset=True)


for operation,title in [("analyze","分析文件"),("compress","压缩 PDF"),("ocr","识别文字"),("pdf-to-word","转换 Word")]:
    app.add_api_route(PREFIX+"/"+operation,uploader(operation),methods=["POST"],summary=title,
                      operation_id=operation.replace("-","_"),status_code=202,**view_response)


@app.get(PREFIX+"/tasks/{id}",summary="查看进度与结果",**view_response)
async def get_job(request:Request,id:str):
    return locate(request,id).view()


@app.delete(PREFIX+"/tasks/{id}",summary="取消任务并移除文件",status_code=204)
async def delete(request:Request,id:str):
    discard(locate(request,id))
    return Response(status_code=204)


class Changes(BaseModel):
    edits:dict[str,str]=Field(max_length=10000)


class Export(BaseModel):
    format:Literal["docx","txt"]


class Reprocess(BaseModel):
    page:int=Field(ge=0)
    rotation:Literal[0,90,180,270]


@app.patch(PREFIX+"/tasks/{id}/content",summary="保存文字校对",**view_response)
async def edit(request:Request,id:str,body:Changes):
    job=locate(request,id,True)
    blocks={b["id"]:b for page in job.pages for b in page["blocks"] if b["type"]!="image"}
    for key,text in body.edits.items():
        if key not in blocks or len(text)>100000:
            raise HTTPException(422,"文字区域已失效或文本过长。")
        if blocks[key]["type"]=="table":
            def shape(s):
                return [len(row.split("\t")) for row in s.split("\n")]
            if shape(text)!=shape(blocks[key]["text"]):
                raise HTTPException(422,"校对表格时请保留原有行数和制表符。")
    for k,v in body.edits.items():
        blocks[k].setdefault("source_text",blocks[k]["text"])
        blocks[k].update(text=v,edited=True)
    if body.edits:
        job.invalidate()
    job.modified=time.monotonic()
    return job.view()


@app.post(PREFIX+"/tasks/{id}/export",summary="导出校对后的文件",status_code=202,**view_response)
async def export(request:Request,id:str,body:Export):
    job=locate(request,id,True)
    if not job.pages:
        raise HTTPException(409,"此任务没有可导出的文字。")
    return job.submit("export",body.model_dump())


@app.post(PREFIX+"/tasks/{id}/reprocess",summary="旋转并重新识别所选页",status_code=202,**view_response)
async def reprocess(request:Request,id:str,body:Reprocess):
    job=locate(request,id,True)
    if body.page>=len(job.pages):
        raise HTTPException(422,"页码越界。")
    return job.submit("reprocess",body.model_dump())


@app.get(PREFIX+"/tasks/{id}/source",summary="读取原件",response_class=Response,
         responses={200:{"content":{"application/octet-stream":{"schema":{"type":"string","format":"binary"}}}}})
async def source(request:Request,id:str):
    return FileResponse(locate(request,id).src)


@app.get(PREFIX+"/tasks/{id}/preview",summary="预览处理后 PDF",response_class=Response,
         responses={200:{"content":{"application/pdf":{"schema":{"type":"string","format":"binary"}}}}})
async def preview(request:Request,id:str,version:Literal["default","target"]="default"):
    job=locate(request,id,True)
    if not job.result or not job.result["preview"]:
        raise HTTPException(404,"暂无可用预览。")
    return FileResponse(result_path(job,version).with_suffix(".pdf"))


def result_path(job,version):
    if version=="target":
        if job.kind!="compress" or not job.result or not job.result.get("target_version"):
            raise HTTPException(404,"没有独立的目标大小版。")
        return job.work/"target.pdf"
    return job.target


@app.get(PREFIX+"/tasks/{id}/download",summary="下载处理结果",response_class=Response,
         responses={200:{"content":{"application/octet-stream":{"schema":{"type":"string","format":"binary"}}}}})
async def download(request:Request,id:str,version:Literal["default","target"]="default"):
    job=locate(request,id,True)
    if not job.target:
        raise HTTPException(409,"请先导出最新内容。")
    path=result_path(job,version)
    suffix="-target" if version=="target" else ""
    return FileResponse(path,filename=Path(job.filename).stem+"-ScanStar"+suffix+path.suffix)


def lan_url():
    configured=os.getenv("SCANSTAR_LAN_URL")
    if configured:
        return configured
    try:
        state=json.loads((ROOT/".runtime/lan.json").read_text())
        parsed=urlsplit(state["url"])
        addr=ipaddress.IPv4Address(parsed.hostname)
        if (abs(time.time()-float(state["at"])) < 20 and addr.is_private and not addr.is_loopback
                and parsed.port==8766 and parsed.scheme=="http"):
            return f"http://{addr}:8766/"
    except (OSError,ValueError,TypeError,KeyError):
        pass
    return None


@app.get(PREFIX+"/qr.png",summary="局域网演示二维码",response_class=Response,
         responses={200:{"content":{"image/png":{"schema":{"type":"string","format":"binary"}}}}})
async def qr():
    dest=lan_url()
    if not dest:
        raise HTTPException(409,"请先使用 局域网启动器（Mac 请双击 Start-ScanStar-LAN.command）开启手机访问。")
    buf=io.BytesIO()
    qrcode.make(dest,border=2).save(buf,format="PNG")
    return Response(buf.getvalue(),media_type="image/png")


@app.get(PREFIX+"/demo.pdf",summary="示例 PDF",response_class=Response,
         responses={200:{"content":{"application/pdf":{"schema":{"type":"string","format":"binary"}}}}})
async def demo():
    return FileResponse(ROOT/"fixtures/demo.pdf")


@app.get(PREFIX+"/health",summary="本机服务状态",response_model=Health)
async def health():
    return {"status":"ok","orientation":(ROOT/"models/orientation.onnx").exists(),
            "paddle":(ROOT/".runtime/pp/bin/python").exists(),"lan":lan_url()}


app.mount("/",StaticFiles(directory=ROOT/"web/dist",html=True,check_dir=False))
