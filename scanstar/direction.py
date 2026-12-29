"""Rotation-equivariant four-way inference for the project's MobileNetV3."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

MODEL = Path(__file__).resolve().parents[1] / "models/orientation.onnx"
MEAN = np.float32([.485, .456, .406])
STD = np.float32([.229, .224, .225])


@lru_cache(1)
def _session():
    import onnxruntime as ort

    config = ort.SessionOptions()
    config.intra_op_num_threads = 2
    return ort.InferenceSession(str(MODEL), sess_options=config,
                                providers=["CPUExecutionProvider"])


def _scores(views):
    # Each clockwise rotation by k maps label y to (y+k) mod 4.
    batch = []
    for view in views:
        x = cv2.resize(view, (224, 224), interpolation=cv2.INTER_AREA)
        rgb = (x[:, :, ::-1].astype(np.float32) / 255 - MEAN) / STD
        batch.extend(np.rot90(rgb, -k) for k in range(4))
    x = np.stack(batch).transpose(0, 3, 1, 2).copy()
    logits = _session().run(["logits"], {"image": x})[0]
    z = logits.reshape(len(views), 4, 4)
    aligned = np.stack([np.roll(z[:, k], -k, axis=1) for k in range(4)], axis=1)
    return aligned.mean(axis=1)


def _prob(z):
    p = np.exp(z-z.max())
    return p/p.sum()


def orientation(bgr: np.ndarray) -> tuple[int, float]:
    """Clockwise degrees and a softmax score. Undo with np.rot90(image, angle//90)."""
    if not MODEL.is_file() or min(bgr.shape[:2]) < 16:
        return 0, 0.0
    whole = _scores([bgr])[0]
    prob = _prob(whole)
    if prob.max() < .90 and min(bgr.shape[:2]) >= 320:
        # A photograph can have non-document pixels around a page. Include
        # central views without changing the assumed aspect or upright axis.
        h, w = bgr.shape[:2]
        crops = [bgr[y:h-y, x:w-x] for y, x in ((h//12, w//12), (h//6, w//6))]
        a, b = _scores(crops)
        prob = _prob((whole * 2 + a + b) / 4)
    return int(prob.argmax()) * 90, float(prob.max())
