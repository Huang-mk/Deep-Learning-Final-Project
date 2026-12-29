"""Compare actual DOCX renderings with source pages. No filenames or text in metrics."""
from pathlib import Path
from collections import Counter
import argparse
import hashlib
import json
import sys
import tempfile
import time
import unicodedata

import cv2
import numpy as np
import pypdfium2 as pdfium
from docx import Document

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scanstar import engine, word
from scanstar.fidelity import render as render_docx


def glyphs(s):
    return Counter("".join(unicodedata.normalize("NFKC",s).split()))


def compare(a,b):
    def render(pg):
        bm=pg.render(scale=1.5)
        try:
            return np.array(bm.to_pil().convert("L"))
        finally:
            bm.close()
    x,y=render(a),render(b)
    if x.shape!=y.shape:
        if abs(x.shape[0]/x.shape[1]-y.shape[0]/y.shape[1])>.01:
            return 0.
        y=cv2.resize(y,(x.shape[1],x.shape[0]))
    # Symmetric ink edge coverage with a 2pt tolerance at 108dpi.
    masks=[cv2.Canny(v,70,140)>0 for v in (x,y)]
    def covered(first,second):
        if not first.any():
            return float(not second.any())
        return float(cv2.dilate(second.astype('uint8'),np.ones((7,7),'uint8'))[first].mean())
    return round(min(covered(*masks),covered(*masks[::-1])),4)


def evaluate(src,folder):
    n,_=engine.analyze(src)
    pages=[engine.parse(src,i,folder) for i in range(n)]
    doc=folder/'result.docx'
    word.write_docx(pages,doc)
    warnings=render_docx(doc,pages,src)
    Document(doc)
    with pdfium.PdfDocument(src) as original, pdfium.PdfDocument(doc.with_suffix('.pdf')) as printed:
        scores=[]
        missing=chars=0
        for i in range(n):
            a=original[i]
            ref=glyphs(a.get_textpage().get_text_bounded())
            chars+=sum(ref.values())
            out=Counter()
            if i<len(printed):
                b=printed[i]
                scores.append(compare(a,b))
                out.update(glyphs(b.get_textpage().get_text_bounded()))
                b.close()
            else:
                scores.append(0.)
            missing+=sum((ref-out).values())
            a.close()
        return dict(pages=n,rendered=len(printed),edge_coverage=scores,warning_count=len(warnings),
                    positioned_pages=sum(bool(p.get('positioned_export')) for p in pages),
                    collision_warning=any("重叠" in w for w in warnings),
                    chars=chars,missing=missing,
                    editable_chars=sum(len(t.text or '') for t in Document(doc)._element.xpath('.//w:t')))


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('folder',type=Path)
    cli.add_argument('--keep',type=Path)
    cli.add_argument('--limit',type=int)
    cli.add_argument('--exclude',type=Path,help='Previous JSON report whose sample IDs must be skipped')
    args=cli.parse_args()
    files=sorted(args.folder.glob('*.pdf'))
    if not files:
        cli.error("no *.pdf in directory")
    seen=set()
    if args.exclude:
        seen={item["sample"] for item in json.loads(args.exclude.read_text(encoding="utf8"))}
    count=0
    for src in files:
        code=hashlib.sha256(src.read_bytes()).hexdigest()[:16]
        if code in seen:
            continue
        if args.limit is not None and count>=args.limit:
            break
        count+=1
        seen.add(code)
        result=dict(sample=code)
        started=time.monotonic()
        with tempfile.TemporaryDirectory() as tmp:
            dest=args.keep/code if args.keep else Path(tmp)
            dest.mkdir(parents=True,exist_ok=True)
            try:
                result.update(evaluate(src,dest))
            except Exception as exc:
                result.update(failure=type(exc).__name__)
            print(json.dumps(dict(**result,seconds=round(time.monotonic()-started,2))),flush=True)


if __name__=='__main__':
    main()
