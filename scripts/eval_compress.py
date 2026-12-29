"""Evaluate delivered files, including rollbacks, on the fixed PDF corpus."""
from pathlib import Path
import argparse,json,sys,time,tempfile,statistics,resource
from collections import defaultdict
from rapidfuzz.distance import Levenshtein
import cv2 as cv
import numpy as np
import pypdfium2 as pdfium

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scanstar.compress import compress,_render
from scanstar.vision import recognize_lite

def render(pdf,i):
    with pdfium.PdfDocument(pdf) as doc:
        return _render(doc,i)


def read(im,angle):
    bgr=cv.cvtColor(np.ascontiguousarray(np.rot90(im,angle//90)),cv.COLOR_RGB2BGR)
    return "".join("".join(r["text"] for r in recognize_lite(bgr)).split())


def measure(row,work):
    src=ROOT/"fixtures/generated"/row["path"]
    started=time.monotonic()
    results={}
    baseline={}
    for mode in ["lossless","balanced","strong"]:
        path=work/(mode+".pdf")
        warnings,meta=compress(src,path,mode)
        saved=1-path.stat().st_size/src.stat().st_size
        assert saved>=0
        same=0
        delta=chars=original_errors=0
        with pdfium.PdfDocument(path) as pdf:
            assert len(pdf)==len(row["pages"])
        for i,p in enumerate(row["pages"]):
            a,t,img=render(src,i)
            b,u,out=render(path,i)
            assert a==b and t==u
            equal=np.array_equal(img,out)
            same+=int(equal)
            if mode=="lossless":
                assert equal
            if row["kind"]=="scan" and mode!="lossless":
                reference="".join(p["text"].split())
                if i not in baseline:
                    baseline[i]=Levenshtein.distance(read(img,p["clockwise"]),reference)
                original_errors+=baseline[i]
                chars+=len(reference)
                if not equal:
                    delta+=Levenshtein.distance(read(out,p["clockwise"]),reference)-baseline[i]
        results[mode]=dict(applied=meta["mode"],saved=round(saved,5),pages=len(row["pages"]),
                           identical=same,ocr_chars=chars,ocr_baseline_errors=original_errors,
                           ocr_error_delta=delta,warnings=warnings,bytes=path.stat().st_size)
    return dict(source=row["path"],kind=row["kind"],input=src.stat().st_size,results=results,
                seconds=round(time.monotonic()-started,2),peak_mb=round(resource.getrusage(0).ru_maxrss/1024,1))


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--split",choices=["dev","test"],default="dev")
    cli.add_argument("--quick",action="store_true")
    args=cli.parse_args()
    manifest=json.loads((ROOT/"fixtures/generated/manifest.json").read_text())
    dest=ROOT/"reports/compression"
    dest.mkdir(exist_ok=True,parents=True)
    data=[]
    with tempfile.TemporaryDirectory() as work:
        for row in sorted(manifest,key=lambda d:d['kind']!="scan"):
            if row["split"]!=args.split or row["kind"] not in ("scan","mixed","compressed","hidden","native","table","column","blank"):
                continue
            result=measure(row,Path(work))
            print(result["source"],{k:(round(v["saved"]*100,1),v["ocr_error_delta"],v["applied"]) for k,v in result["results"].items()},flush=True)
            data.append(result)
            if args.quick:
                break
            (dest/(args.split+".json")).write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n")
    for k in sorted(set(row["kind"] for row in data)):
        for mode in ("lossless","balanced","strong"):
            group=[d["results"][mode] for d in data if d["kind"]==k]
            print(k,mode,round(statistics.median(d["saved"] for d in group)*100,2),sum(d["ocr_error_delta"] for d in group),sum(d["ocr_chars"] for d in group))

if __name__=="__main__":
    main()
