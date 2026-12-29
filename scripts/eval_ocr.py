"""Measure page extraction, DOCX round-trip and stress handling with real inference."""
from pathlib import Path
import sys,argparse, json, tempfile, time, threading, os, traceback
import hashlib
import psutil
from rapidfuzz.distance import Levenshtein as edit
import unicodedata

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scanstar import engine,vision,word
from scanstar.fidelity import render as render_docx
from scripts.eval_layout import read_docx

def norm(text):
    return "".join(unicodedata.normalize("NFKC",text).split())


def measure(expected,actual):
    a,b=norm(expected),norm(actual)
    ops=edit.editops(a,b)
    return dict(ref=len(a),hyp=len(b),errors=len(ops),
                changes=[dict(op=op.tag,ref=a[op.src_pos:op.src_pos+1],hyp=b[op.dest_pos:op.dest_pos+1])
                         for op in ops[:12]])


class Memory:
    def __init__(self):
        self.done=threading.Event()
        self.peak=0
        self.worker=threading.Thread(target=self.monitor,daemon=True)
    def monitor(self):
        main=psutil.Process()
        while not self.done.wait(.2):
            try:
                size=sum(proc.memory_info().rss for proc in [main]+main.children(recursive=True))
                self.peak=max(self.peak,size)
            except psutil.Error:
                pass
    def __enter__(self):
        self.worker.start()
        return self
    def __exit__(self,*args):
        self.done.set()
        self.worker.join()


def run(item,temp,options):
    src=ROOT/"fixtures/generated"/item["path"]
    started=time.monotonic()
    data={"path":src.name,"kind":item["kind"],"split":item["split"],"pages":[]}
    with Memory() as memory:
        try:
            n,_=engine.analyze(src)
            assert n==len(item["pages"])
            pages=[]
            for i,truth in enumerate(item["pages"]):
                t=time.monotonic()
                page=engine.parse(src,i,temp,**options)
                pages.append(page)
                got="\n".join(b["text"] for b in page["blocks"])
                result=measure(truth["text"],got)
                result.update(seconds=round(time.monotonic()-t,2),warnings=page["warnings"],
                              stages=page["processing"],correct_angle=truth.get("clockwise"),
                              candidates=sum(bool(b.get("candidates")) for b in page["blocks"]))
                data["pages"].append(result)
                print(src.name,i,round(time.monotonic()-t,2),result["errors"],result["ref"],result["warnings"],flush=True)
            if item["kind"] in ("scan","stress","mixed","photo","hidden","compressed","blank"):
                out=temp/"result.docx"
                word.write_docx(pages,out)
                data["preview"]=render_docx(out,pages,src)
                data["has_preview"]=out.with_suffix(".pdf").is_file()
                parts,*_=read_docx(out)
                data["docx"]=measure("".join(p["text"] for p in item["pages"]),"".join(t for t,c in parts))
                data["sections"]=len(parts)
        except engine.InputError as exc:
            data["rejected"]=str(exc)
            if item["kind"] not in ("encrypted","damaged"):
                data["failure"]=str(exc)
        except Exception as exc:
            traceback.print_exc()
            data["failure"]=str(exc)
    data.update(seconds=round(time.monotonic()-started,2),peak_rss_mib=round(memory.peak/2**20,1))
    return data


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--split",choices=["dev","test"],default="dev")
    cli.add_argument("--kinds",nargs="+",default=["photo","scan","mixed","hidden","compressed","blank","damaged","encrypted","stress"])
    cli.add_argument("--sample",type=int,default=0)
    cli.add_argument("--tag",default="")
    cli.add_argument("--ablate",choices=["enhance","retry","angle"])
    args=cli.parse_args()
    records=json.loads((ROOT/"fixtures/generated/manifest.json").read_text())
    report=ROOT/"reports/ocr"
    report.mkdir(exist_ok=True,parents=True)
    files=["vision.py","direction.py","engine.py","layout.py","word.py","paddle_worker.py",
           "preview.py","fidelity.py","paragraph.py","../models/paragraph.npz"]
    revision=hashlib.sha256(b"".join((ROOT/"scanstar"/f).read_bytes() for f in files)).hexdigest()
    for kind in args.kinds:
        matches=[r for r in records if r["kind"]==kind and r["split"]==args.split]
        if args.sample:
            matches=matches[:args.sample]
        payload={"revision":revision,"engine":os.getenv("SCANSTAR_ENGINE","default"),"ablation":args.ablate,"records":[]}
        for item in matches:
            opts={}
            if args.ablate=="angle":
                opts["rotation"]=0
            elif args.ablate:
                opts[args.ablate]=False
            with tempfile.TemporaryDirectory() as tmp:
                payload["records"].append(run(item,Path(tmp),opts))
            file=report/f"{kind}-{args.split}{args.tag}.json"
            file.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")
    vision.paddle.stop()

if __name__=="__main__":
    main()
