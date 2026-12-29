"""Verify the deployed inference path separately from the training checkpoint."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import cv2
import numpy as np
from PIL import Image, ImageOps

from benchmark import own, public, score as single_score
from generate import CACHE, PAGES, ROOT, layouts

sys.path.insert(0, str(ROOT.parent))
from scanstar.direction import MODEL, orientation

REPORT = ROOT.parent / "reports" / "orientation"
ANGLES = [0, 90, 180, 270]


def holdout():
    directory = CACHE / "holdout"
    directory.mkdir(parents=True, exist_ok=True)
    for row in json.loads((ROOT/"holdout.json").read_text()):
        url = row["url"]
        path = directory / url.rsplit("/", 1)[-1]
        if not path.exists():
            owner, repo, branch, filename = url.removeprefix("https://raw.githubusercontent.com/").split("/", 3)
            mirror = f"https://cdn.jsdelivr.net/gh/{owner}/{repo}@{branch}/{filename}"
            for candidate in (mirror, url):
                try:
                    with urlopen(candidate, timeout=60) as stream:
                        data = stream.read()
                except (TimeoutError, URLError):
                    continue
                if hashlib.sha256(data).hexdigest() == row["sha256"]:
                    break
            else:
                raise ValueError(f"Could not retrieve a checksum-matched copy of {path.name}.")
            path.write_bytes(data)
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"Please verify {path.name} against the source.")
        yield path, row["clockwise"], row["url"]


def synth():
    for template, group in layouts().items():
        if group != "test":
            continue
        for i, (page, _) in enumerate(np.load(PAGES / f"{template:03d}.npy")):
            yield cv2.cvtColor(page, cv2.COLOR_GRAY2BGR), {"source": f"{template}/{i}"}


def photos(items):
    for path, angle, url in items:
        with Image.open(path) as im:
            bgr = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))[:, :, ::-1].copy()
        meta = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    source_angle=angle, source=url)
        yield np.rot90(bgr, angle // 90), meta


def score(samples, threshold=.65):
    mat = np.zeros((4, 4), np.int64)
    low = saved = 0
    detail, latencies = [], []
    for upright, row in samples:
        row["angles"], row["confidence"] = [], []
        for i, angle in enumerate(ANGLES):
            image = np.ascontiguousarray(np.rot90(upright, -i))
            start = time.perf_counter()
            y, certainty = orientation(image)
            latencies.append((time.perf_counter() - start) * 1000)
            mat[i, y//90] += 1
            low += int(certainty < threshold)
            saved += int((0 if certainty < threshold else y) == angle)
            row["angles"].append(y)
            row["confidence"].append(round(certainty, 5))
        detail.append(row)
    if not detail:
        raise ValueError("No evaluation images")
    eligible = len(detail) * 4
    return dict(onnx_sha256=hashlib.sha256(MODEL.read_bytes()).hexdigest(),
                n_originals=len(detail), n_views=eligible, classes_clockwise=ANGLES,
                confusion=mat.tolist(), accuracy=float(mat.trace()/eligible),
                threshold=threshold, below_threshold=low, keep_input_if_uncertain=saved/eligible,
                latency_median_ms=round(float(np.median(latencies)), 3),
                latency_p95_ms=round(float(np.percentile(latencies, 95)), 3),
                examples=detail if len(detail)<=60 else [r for r in detail if r["angles"]!=ANGLES])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("group", choices=["synthetic", "dev", "holdout", "local"])
    p.add_argument("--upright", type=Path, help="Local upright pictures with EXIF applied")
    args = p.parse_args()
    if args.group == "local" and not args.upright:
        p.error("local requires --upright")
    samples = {
        "synthetic": synth,
        "dev": lambda: photos(public()),
        "holdout": lambda: photos(holdout()),
        "local": lambda: photos(own(args.upright)),
    }[args.group]()
    result = score(samples)
    folder = CACHE if args.group == "local" else REPORT
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"multiview-{args.group}.json"
    out.write_text(json.dumps(result, indent=2)+"\n")
    print(out, {k:v for k,v in result.items() if k not in ("examples", "onnx_sha256")})
    if args.group == "holdout":
        baseline = single_score(holdout())
        (REPORT/"single-holdout.json").write_text(json.dumps(baseline, indent=2)+"\n")
        print("Single-view top-1", baseline["accuracy"])
