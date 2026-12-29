"""Score user-owned photos against transcripts, without retaining images or text."""
import argparse
from pathlib import Path
import json
import statistics
from tempfile import TemporaryDirectory
import sys
from time import monotonic

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scanstar.engine import parse
from scanstar.vision import paddle
from scripts.eval_ocr import Memory,measure


def evaluate(directory):
    images=sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in (".jpg",".jpeg",".png"))
    if not images:
        raise ValueError("需要 JPG 或 PNG 照片及逐张同名的 TXT 真值文件。")
    if len({p.stem for p in images})!=len(images):
        raise ValueError("图片主文件名不能重复。")
    for path in images:
        if not path.with_suffix(".txt").is_file():
            raise ValueError(f"{path.name} 缺少配对 TXT 文件")
    data=[]
    for index,path in enumerate(images,1):
        reference=path.with_suffix(".txt").read_text(encoding="utf-8-sig")
        if not reference.strip():
            raise ValueError(f"第 {index} 张的参考文本不能为空")
        t=monotonic()
        with TemporaryDirectory() as tmp, Memory() as memory:
            try:
                result=parse(path,0,Path(tmp))
                text="\n".join(b["text"] for b in result["blocks"] if b["type"]!="image")
                failed=False
            except Exception:
                # Never silently discard a difficult input from the denominator.
                text=""
                failed=True
        counts=measure(reference,text)
        data.append(dict(index=index,reference=counts["ref"],errors=counts["errors"],
                         failed=failed,seconds=round(monotonic()-t,3),
                         peak_mib=round(memory.peak/2**20,1)))
    n=sum(r["reference"] for r in data)
    e=sum(r["errors"] for r in data)
    return dict(photos=len(data),reference=n,errors=e,accuracy=1-e/n,
                failures=sum(r["failed"] for r in data),
                median_seconds=statistics.median(r["seconds"] for r in data),
                worst_index=max(data,key=lambda r:r["errors"]/r["reference"])["index"],records=data)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(evaluate(args.folder),indent=2))
    finally:
        paddle.stop()
