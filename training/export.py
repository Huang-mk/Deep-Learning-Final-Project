"""Export a standard RGB NCHW model and independently verify the service input contract."""
import hashlib
import json
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch

from train import ROOT, REPORT, WEIGHTS, MEAN, STD, classifier, input_split


def export():
    torch.set_num_threads(4)
    path = ROOT.parent / "models" / "orientation.onnx"
    path.parent.mkdir(exist_ok=True)
    net = classifier(False)
    net.load_state_dict(torch.load(WEIGHTS, map_location="cpu", weights_only=True))
    net.eval()
    torch.onnx.export(
        net, torch.zeros(1,3,224,224), str(path), opset_version=17,
        input_names=["image"], output_names=["logits"],
        dynamic_axes={"image":{0:"batch"}, "logits":{0:"batch"}}, dynamo=False,
    )
    onnx.checker.check_model(onnx.load(path))
    config = ort.SessionOptions()
    config.intra_op_num_threads = 4
    session = ort.InferenceSession(str(path), config, providers=["CPUExecutionProvider"])
    test = input_split("test")[:,0].numpy()
    mat = np.zeros((4,4), np.int64)
    max_delta = 0.
    for base in range(0, len(test), 8):
        batch = [np.rot90(page, -k) for page in test[base:base+8] for k in range(4)]
        rgb = np.stack(batch)[:,None].astype(np.float32)/255
        inputs = (rgb - np.float32(MEAN)[None,:,None,None]) / np.float32(STD)[None,:,None,None]
        logits = session.run(["logits"], {"image":inputs})[0]
        with torch.no_grad():
            reference = net(torch.from_numpy(inputs)).numpy()
        assert np.allclose(reference, logits, atol=1e-4)
        max_delta = max(float(np.abs(reference - logits).max()), max_delta)
        for index, pred in enumerate(logits.argmax(axis=1)):
            mat[index % 4,pred] += 1
    single = session.run(["logits"], {"image":inputs[:1]})[0]
    assert np.allclose(single, logits[:1], atol=1e-4)
    summary = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), size_bytes=path.stat().st_size,
                   classes_clockwise=[0,90,180,270], mean=MEAN, std=STD, dynamic_batch=True,
                   max_pytorch_vs_onnx_delta=max_delta, confusion=mat.tolist(),
                   accuracy=mat.trace()/mat.sum(), n=int(mat.sum()))
    (REPORT / "onnx.json").write_text(json.dumps(summary, indent=2))
    print(summary)


if __name__ == "__main__":
    export()
