"""Single process owning the Paddle runtime, communicates only over local pipes."""
import os
import sys
import json
import traceback
from functools import lru_cache
from pathlib import Path

pipe = os.fdopen(os.dup(sys.stdout.fileno()), "w")
os.dup2(sys.stderr.fileno(),sys.stdout.fileno())
os.environ.update(PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True", OMP_NUM_THREADS="3", MKL_NUM_THREADS="3",
                  OPENBLAS_NUM_THREADS="1", FLAGS_use_mkldnn="0")
import cv2
import numpy as np
from paddleocr import PaddleOCR, PPStructureV3, LayoutDetection, TableStructureRecognition, TextImageUnwarping

root = Path(__file__).resolve().parents[1]/"models/paddle"
def model(prefix,name):
    return {prefix+"_model_name":name,prefix+"_model_dir":str(root/name)}
params = {**model("text_detection","PP-OCRv5_mobile_det"),
          **model("text_recognition","PP-OCRv5_server_rec"),
          "use_doc_orientation_classify":False, "use_doc_unwarping":False,
          "use_textline_orientation":False,"text_recognition_batch_size":4,
          "text_det_limit_side_len":1920,"text_det_limit_type":"max",
          "device":"cpu","enable_mkldnn":False,"cpu_threads":3}

@lru_cache(1)
def ocr():
    return PaddleOCR(**params)

@lru_cache(1)
def layout():
    return PPStructureV3(**params,**model("layout_detection","PP-DocLayout-S"),
                         **model("region_detection","PP-DocBlockLayout"),
                         use_region_detection=True, use_table_recognition=False,
                         use_formula_recognition=False,use_chart_recognition=False,
                         use_seal_recognition=False)

@lru_cache(3)
def single(name):
    cls={"PP-DocLayout-S":LayoutDetection,"SLANet_plus":TableStructureRecognition,"UVDoc":TextImageUnwarping}[name]
    return cls(model_name=name,model_dir=str(root/name),device="cpu",enable_mkldnn=False,cpu_threads=3)

def parse(img,photo=False):
    # Avoid running detection and recognition twice on plain one-column
    # pages. Use the full PP-Structure pipeline for tables, figures and
    # side-by-side regions, where the geometric reading order is ambiguous.
    regions = next(single("PP-DocLayout-S").predict_iter(img))["boxes"]
    side_by_side = any(
        a["coordinate"][2] < b["coordinate"][0]
        and max(a["coordinate"][1], b["coordinate"][1]) < min(a["coordinate"][3], b["coordinate"][3])
        for a in regions for b in regions)
    # On photos we already have fine line boxes. The full pipeline runs
    # another OCR pass and can coalesce both columns and illustrations into
    # one large image. Keep the independent regions except for table markup.
    if photo and not any(r["label"]=="table" for r in regions):
        return [{"type":r["label"],"bbox":list(map(int,r["coordinate"])),"text":""} for r in regions]
    if not side_by_side and not any(r["label"] in ("table","formula","image","chart") for r in regions):
        return [{"type":r["label"],"bbox":list(map(int,r["coordinate"])),"text":""} for r in regions]
    result=next(layout().predict_iter(img))
    blocks=[]
    for b in result.json["res"]["parsing_res_list"]:
        box=list(map(int,b["block_bbox"]))
        kind=b["block_label"]
        d={"type":kind,"bbox":box,"text":str(b.get("block_content",""))}
        if kind=="table":
            x,y,r,s=box
            part=img[max(y,0):s,max(x,0):r]
            if part.size:
                try:
                    cells=next(single("SLANet_plus").predict_iter(part))
                    grid=cells["structure"]
                    txt=next(ocr().predict_iter(part))
                    from html import escape
                    snippets=[""]*len(cells["bbox"])
                    for text,poly in zip(txt["rec_texts"],txt["rec_polys"]):
                        point=tuple(map(float,np.mean(poly,axis=0)))
                        for i,polygon in enumerate(cells["bbox"]):
                            if cv2.pointPolygonTest(np.array(polygon,np.float32).reshape(-1,2),point,False)>=0:
                                snippets[i]+=escape(text)
                                break
                    pieces="".join(grid).split("</td>")
                    if len(pieces)-1==len(snippets) and any(snippets):
                        d["html"]="".join(a+v+"</td>" for a,v in zip(pieces,snippets))+pieces[-1]
                except Exception:
                    traceback.print_exc()
        blocks.append(d)
    return blocks

@lru_cache(1)
def grid_model():
    """Expose UVDoc's low-resolution sampling grid for reversible OCR."""
    import tempfile
    from paddle.inference import Config, create_predictor
    folder = root / "UVDoc"
    graph = json.loads((folder / "inference.json").read_text())
    ops = graph["program"]["regions"][0]["blocks"][0]["ops"]
    upsample, transpose, sample, fetch = ops[-4:]
    if [op["#"].split(".")[-1] for op in ops[-4:]] != [
            "bilinear_interp", "transpose", "grid_sample", "fetch"]:
        raise ValueError("Unsupported UVDoc sampling graph")
    # Read the coarse mapping before bilinear upsampling and grid_sample.
    grid_input = upsample["I"][0]
    output = next(op["O"][0] for op in reversed(ops[:-4])
                  if isinstance(op.get("O"), list) and op["O"]
                  and op["O"][0]["%"] == grid_input["%"])
    fetch["I"] = [grid_input]
    fetch["O"][0]["TT"] = output["TT"]
    ops[-4:] = [fetch]
    with tempfile.TemporaryDirectory() as folder_name:
        program = Path(folder_name)/"sampling.json"
        program.write_text(json.dumps(graph))
        cfg = Config(str(program), str(folder/"inference.pdiparams"))
        cfg.disable_gpu()
        cfg.disable_mkldnn()
        cfg.set_cpu_math_library_num_threads(3)
        cfg.disable_glog_info()
        return create_predictor(cfg)


def uv_grid(img):
    predictor = grid_model()
    x = np.ascontiguousarray(img.transpose(2,0,1)[None], dtype="float32") / 255.
    tensor = predictor.get_input_handle(predictor.get_input_names()[0])
    tensor.reshape(x.shape)
    tensor.copy_from_cpu(x)
    predictor.run()
    field = predictor.get_output_handle(predictor.get_output_names()[0]).copy_to_cpu()
    return field[0].transpose(1,2,0).tolist()


def infer(op,img):
    if op=="grid":
        return uv_grid(img)
    if op in ("layout","photo_layout"):
        return parse(img,photo=op=="photo_layout")
    if op=="unwarp":
        import base64
        res=next(single("UVDoc").predict_iter(img))
        return base64.b64encode(cv2.imencode(".png",res["doctr_img"])[1]).decode()
    res=next(ocr().predict_iter(img))
    return [{"text":str(t),"confidence":float(s),"bbox":list(map(int,b))}
            for t,s,b in zip(res["rec_texts"],res["rec_scores"],res["rec_boxes"]) if t.strip()]

while header:=sys.stdin.buffer.readline():
    try:
        op,size=header.split()
        buf=sys.stdin.buffer.read(int(size))
        img=cv2.imdecode(np.frombuffer(buf,np.uint8),cv2.IMREAD_COLOR)
        out={"data":infer(op.decode(),img)}
    except Exception as exc:
        traceback.print_exc()
        out={"error":str(exc)}
    print(json.dumps(out,ensure_ascii=True),file=pipe,flush=True)
