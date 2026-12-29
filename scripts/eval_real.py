"""Measure ScanStar OCR against fixed, visually transcribed areas in real photos.

Use the full, unrotated input files, not crops or OCR output as reference.
Only distances and bounding boxes are published. Full OCR stays in .runtime.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time
import unicodedata
from PIL import Image

from rapidfuzz.distance import Levenshtein

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scanstar.engine import _open_image
from scanstar.vision import Reader, paddle

OUT = ROOT / "reports/real"
CACHE = ROOT / ".runtime/real"
PHOTO = ROOT / "training/.cache/holdout"
LIST = ROOT / "training/holdout.json"
LABELS = OUT / "regions.json"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(text):
    # Same rules as eval_ocr.py: keep case and punctuation, ignore white space.
    return "".join(unicodedata.normalize("NFKC", text).split())


def predict(path):
    with _open_image(path) as im:
        im.thumbnail((4200, 4200), Image.Resampling.LANCZOS)
        start = time.perf_counter()
        reader = Reader(photo=True)
        rows = reader.read(im)
        elapsed = time.perf_counter()-start
        return dict(path=path.name,sha256=digest(path),width=im.width,height=im.height,
                    processing=reader.stats,warnings=reader.warnings,seconds=round(elapsed,3),
                    rows=rows)


def grade(regions, result):
    scale = 1350 / result["width"]
    matches = [[] for _ in regions]
    for row in result["rows"]:
        l, t, r, b = row["bbox"]
        x,y = (l+r)*.5*scale, (t+b)*.5*scale
        for index, (bounds, text) in enumerate(regions):
            if bounds[0] <= x < bounds[2] and bounds[1] <= y < bounds[3]:
                matches[index].append(row)
                break
    comparisons=[]
    for (bounds, text), selected in zip(regions,matches):
        hyp = normalize("".join(row["text"] for row in selected))
        ref = normalize(text)
        diff = Levenshtein.editops(ref,hyp)
        ops = {op:sum(e.tag==op for e in diff) for op in ("insert","delete","replace")}
        comparisons.append(dict(region=bounds,lines=len(selected),reference=len(ref),
                                hypothesis=len(hyp),errors=len(diff),edit_counts=ops,
                                boxes=[row["bbox"] for row in selected]))
    return comparisons


def totals(items):
    size = sum(row["reference"] for row in items)
    errors = sum(row["errors"] for row in items)
    return dict(reference=size, errors=errors, accuracy=round(1-errors/size,6),
                regions=len(items), exact=sum(row["errors"]==0 for row in items),
                missing=sum(row["lines"]==0 for row in items))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cached", action="store_true",help="Only re-score the prepared local outputs")
    args=parser.parse_args()
    samples=json.loads(LABELS.read_text(encoding="utf-8"))
    sources={v["url"].rsplit("/",1)[1]:v for v in json.loads(LIST.read_text())}
    CACHE.mkdir(exist_ok=True,parents=True)
    rows=[]
    try:
        for sample in samples:
            name=sample["name"]
            src=PHOTO/name
            meta=sources[name]
            if not src.is_file() or digest(src)!=meta["sha256"]:
                raise SystemExit(f"Missing or unexpected input: {src}; see training/README.md.")
            cache=CACHE/(src.stem+"-revised.json")
            if args.cached:
                data=json.loads(cache.read_text(encoding="utf-8"))
            else:
                data=predict(src)
                cache.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
            if data["sha256"]!=meta["sha256"]:
                raise SystemExit(f"Unexpected cached input: {name}")
            details=grade(sample["regions"],data)
            metrics=totals(details)
            print(name,metrics,data["seconds"],flush=True)
            rows.append(dict(name=name,label=sample["label"],url=meta["url"],sha256=meta["sha256"],
                             seconds=data["seconds"],processing=data["processing"],warnings=data["warnings"],
                             **metrics,details=details))
    finally:
        paddle.stop()
    overall=totals([x for r in rows for x in r["details"]])
    overall.update(photos=len(rows),seconds=round(sum(i["seconds"] for i in rows),3),
                   median_seconds=statistics.median(i["seconds"] for i in rows))
    payload=dict(vision_sha256=digest(ROOT/"scanstar/vision.py"),worker_sha256=digest(ROOT/"scanstar/paddle_worker.py"),
                 labels_sha256=digest(LABELS),orientation_sha256=digest(ROOT/"models/orientation.onnx"),
                 input_scale_width=1350,totals=overall,results=rows)
    print(overall)
    (OUT/"metrics.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
