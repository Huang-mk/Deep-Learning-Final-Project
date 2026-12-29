"""External image orientation check. No images from this script are used for training."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from generate import ROOT, CACHE

DOC = "https://raw.githubusercontent.com/fh2019ustc/DocTr/main/distorted/"
PADDLE = "https://paddle-model-ecology.bj.bcebos.com/paddlex/imgs/demo_image/"
SOURCES = {
    "25.jpg":(DOC,0), "48_2%20copy.png":(DOC,0), "51_1%20copy.png":(DOC,0),
    "doc_test.jpg":(PADDLE,0), "img_rot180_demo.jpg":(PADDLE,180),
}


def public():
    directory = CACHE / "photo"
    directory.mkdir(parents=True, exist_ok=True)
    for name,(base,angle) in SOURCES.items():
        url = base + name
        path = directory / (("photo-" if base == DOC else "") + name)
        if not path.exists():
            with urlopen(url, timeout=90) as src:
                path.write_bytes(src.read())
        yield path, angle, url


def own(directory):
    for p in sorted(directory.iterdir()):
        if p.is_file() and p.suffix.lower() in (".jpg",".jpeg",".png"):
            yield p, 0, None


def score(items):
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    session = ort.InferenceSession(str(ROOT.parent / "models" / "orientation.onnx"),
                                   opt, providers=["CPUExecutionProvider"])
    mat = np.zeros((4,4),np.int64)
    detail = []
    for path,angle,url in items:
        with Image.open(path) as im:
            rgb = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
        thumbnail = cv2.resize(rgb, (224,224), interpolation=cv2.INTER_AREA)
        images = np.stack([np.rot90(thumbnail, angle//90 - k) for k in range(4)])
        x = (images.astype("float32")/255 - np.float32([.485,.456,.406])) / np.float32([.229,.224,.225])
        logits = session.run(None, {"image":x.transpose(0,3,1,2).copy()})[0]
        prob = np.exp(logits - logits.max(1,keepdims=True))
        prob /= prob.sum(1,keepdims=True)
        pred = prob.argmax(1)
        mat[np.arange(4),pred] += 1
        detail.append(dict(source=url, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                           source_angle=angle, predicted=(pred*90).tolist(),
                           confidence=[round(float(p),5) for p in prob.max(1)]))
    if not detail:
        raise ValueError("No JPG or PNG photos found")
    return dict(n=len(detail), rotations_per_image=4, classes_clockwise=[0,90,180,270],
                confusion=mat.tolist(), accuracy=mat.trace()/mat.sum(), data=detail)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--upright", type=Path, help="Optional directory with upright photos after EXIF")
    args = p.parse_args()
    result = score(own(args.upright) if args.upright else public())
    out = CACHE / "local-test.json" if args.upright else ROOT.parent/"reports/orientation/external.json"
    out.write_text(json.dumps(result, indent=2))
    print(out, result["accuracy"], result["confusion"])
