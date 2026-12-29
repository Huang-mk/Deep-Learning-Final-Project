"""Paired OCR experiments on fixed, labelled synthetic development pages."""
from __future__ import annotations
import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import sys
import time
import unicodedata

from PIL import Image
from rapidfuzz.distance import Levenshtein

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scanstar.vision import Reader, paddle

SOURCE = ROOT / "fixtures/generated"
OUT = ROOT / "reports/ablation"
DATA = OUT / "results.json"


def norm(txt):
    return "".join(unicodedata.normalize("NFKC", txt).split())


def measure(ref, rows):
    pred = norm("".join(r["text"] for r in rows))
    ops = Levenshtein.editops(ref, pred)
    examples = []
    for op in ops[:5]:
        i,j = op.src_pos,op.dest_pos
        examples.append(dict(op=op.tag, reference=ref[max(0,i-4):i+5],
                             hypothesis=pred[max(0,j-4):j+5], position=i))
    return dict(chars=len(ref), predicted=len(pred), errors=len(ops),
                edits=dict(Counter(op.tag for op in ops)), examples=examples,
                cer=round(len(ops)/len(ref),6))


class Observed(Reader):
    def _second_pass(self, image, rows):
        self.first = copy.deepcopy(rows)
        start=time.perf_counter()
        super()._second_pass(image, rows)
        self.retry_time=time.perf_counter()-start
        self.alternatives=[
            dict(index=i,first_text=a["text"],confidence=round(a["confidence"],4),
                 chosen=b["text"],candidates=b["candidates"])
            for i,(a,b) in enumerate(zip(self.first,rows)) if b.get("candidates")
        ]


def run(im,truth,mode):
    obj=Observed(rotation=0 if mode=="no_direction" else None, photo=True,
                 enhance=mode!="no_enhancement",retry=True)
    start=time.perf_counter()
    rows=obj.read(im)
    elapsed=time.perf_counter()-start
    if any("切换" in s for s in obj.warnings):
        raise RuntimeError("Paddle inference unavailable. No mixing of inference engines.")
    final=measure(truth,rows)
    final.update(seconds=round(elapsed,3),retry_seconds=round(obj.retry_time,3),
                 processing=obj.stats[0],warnings=obj.warnings,alternatives=obj.alternatives,
                 first=measure(truth,obj.first))
    print(mode, "errors", final["errors"], "of",len(truth),"candidates",len(obj.alternatives),
          round(elapsed,2),"sec",flush=True)
    return final


def collect():
    manifest=json.loads((SOURCE/"manifest.json").read_text())
    records={r["path"]:r["pages"][0] for r in manifest if r["kind"]=="photo" and r["split"]=="dev"}
    assert len(records)==5 and sorted(r["clockwise"] for r in records.values())==[0,0,90,180,270]
    digest=hashlib.sha256()
    for path in ["scanstar/vision.py","scanstar/direction.py","scanstar/paddle_worker.py",
                 "models/orientation.onnx","models/paddle.sha256.json"]:
        digest.update((ROOT/path).read_bytes())
    data=dict(revision=digest.hexdigest(),source="synthetic development pages",records=[])
    samples=[(file,1.) for file in sorted(records)]
    samples.extend((f"photo-dev-{number:02}.jpg",.46) for number in (1,3,5))
    for filename,scale in samples:
        entry=records[filename]
        with Image.open(SOURCE/filename) as image:
            im=image.convert("RGB")
        if scale!=1.:
            im=im.resize((round(im.width*scale), round(im.height*scale)),Image.Resampling.LANCZOS)
        angle=entry["clockwise"]
        print(filename,scale,angle,flush=True)
        record=dict(filename=filename,source_sha256=hashlib.sha256((SOURCE/filename).read_bytes()).hexdigest(),
                    scale=scale,angle=angle,size=im.size)
        data["records"].append(record)
        modes=["full"]
        if scale==1.0:
            modes.extend(["no_enhancement"])
            if angle:
                modes.append("no_direction")
        for mode in modes:
            record[mode]=run(im,norm(entry["text"]),mode)
            DATA.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
    return data


def summarize(data):
    samples=data["records"]
    assert len(samples)==8 and all("full" in row for row in samples)
    whole=[row for row in samples if row["scale"]==1.]
    rotated=[row for row in whole if row["angle"]]
    reduced=[row for row in samples if row["scale"]<1.]
    summary={}
    def contrast(name, items, before):
        left=[row[before] if before!="no_retry" else row["full"]["first"] for row in items]
        right=[row["full"] for row in items]
        n=sum(p["chars"] for p in right)
        e0=sum(p["errors"] for p in left)
        e1=sum(p["errors"] for p in right)
        summary[name]=dict(n=len(items),characters=n,before=e0,after=e1,
                           before_cer=e0/n,after_cer=e1/n,delta_points=(e1-e0)/n*100)
        return f"| {name} | {len(items)} | {n} | {e0} | {e1} | {e0/n:.2%} | {e1/n:.2%} | {(e1-e0)/n*100:+.2f} |"
    lines=[
        "# OCR 处理步骤对识别误差的影响","",
        "使用固定的五张中英文合成开发图。各张均带斜拍、阴影、噪声和 JPEG 压缩，其中三张还带方向旋转。"
        "对编号 01、03、05 的图像用 Lanczos 缩小至原宽高的 46%，另测小字。"
        "三张缩小图与原图相关，单列报告。这组实验不能代替真实手机实拍验收。","",
        "| 启用的步骤 | 图数 | 参考字符 | 关闭时错误 | 启用后错误 | 关闭时 CER | 启用后 CER | CER 变化（百分点） |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        contrast("方向纠正，旋转图",rotated,"no_direction"),
        contrast("透视、倾斜和阴影增强，原尺寸",whole,"no_enhancement"),
        contrast("二次识别，原尺寸",whole,"no_retry"),
        contrast("二次识别，缩小图",reduced,"no_retry"),"",
        "每次仅切换表内对应步骤，其余使用项目默认设置。方向对照组将纠正角度固定为 0°，保留其他图像处理。"
        "图像增强对照关闭透视、轻微倾斜与光照处理，因此只能估计三项合计影响。"
        "二次识别的对照直接读取同一次推理中重识别前的文字，消除重复推理波动。","",
        "按 OCR 输出顺序拼接各行，执行 Unicode NFKC 归一化并去除空白，保留标点和大小写。"
        "字符错误率 CER 等于替换、删除、插入的总编辑距离除以参考字符总数，负变化表示错误减少。"
        "这里评估识别模块输出，Word 中的段落、表格与阅读顺序见独立版面测试。","",
        "## 各页错误数和复识情况","",
        "| 图片 | 尺寸比例 | 原始角度 | 模型角度 | 固定原向 | 关闭增强 | 首轮 | 完整 | 复识行 | 多候选行 | 自动改写行 | 完整耗时（秒） |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    ]
    pairs=[]
    for row in samples:
        p=row["full"]
        choices=p["alternatives"]
        multiple=[c for c in choices if len(c["candidates"])>1]
        changed=[c for c in choices if c["first_text"]!=c["chosen"]]
        pairs.extend((row,c) for c in multiple)
        before=row.get("no_direction",{}).get("errors","—")
        plain=row.get("no_enhancement",{}).get("errors","—")
        lines.append(f'| {row["filename"]} | {row["scale"]:.0%} | {row["angle"]}° | '
                     f'{p["processing"]["rotation"]}° | {before} | {plain} | {p["first"]["errors"]} | '
                     f'{p["errors"]} | {len(choices)} | {len(multiple)} | {len(changed)} | {p["seconds"]:.2f} |')
    lines.extend(["","首张计入加载模型开销。完整耗时取一次处理的墙钟时间，受并发负载影响。横线表示该项未测。","",
                  "## 校对与失败案例",""])
    changed=sum(1 for row,c in pairs if c["chosen"]!=c["first_text"])
    total=sum(len(row["full"]["alternatives"]) for row in samples)
    summary["retry_counts"]={"retried":total,"multiple":len(pairs),"changed":changed}
    lines.append(f"完整流程下共有 {total} 行进入复识，{len(pairs)} 行出现不同候选，{changed} 行被自动改写。"
                 "含数字的候选组遵守保留原文的规则，需人工检查候选。")
    lines.append("")
    for rewritten in (True, False):
        matches=[(row,c) for row,c in pairs if (c["first_text"]!=c["chosen"])==rewritten]
        if not matches:
            continue
        row,c=next(((r,c) for r,c in matches if r["scale"]==1.0 and
                    (rewritten or any(j.isdigit() for j in c["first_text"]))),matches[0])
        start=f'- {row["filename"]}（{row["scale"]:.0%}）第 {c["index"]+1} 行首轮读作「{c["first_text"].strip()}」，置信度 {c["confidence"]:.3f}。'
        end=(f'复识后输出「{c["chosen"].strip()}」。' if rewritten else
             f'备选读法「{c["candidates"][-1].strip()}」与原文有差异，程序保留首轮结果供校对。')
        lines.append(start+end)
    for group in [whole,reduced]:
        row=max(group,key=lambda r:r["full"]["cer"])
        p=row["full"]
        if p["examples"]:
            err=p["examples"][0]
            lines.append(f'- {row["filename"]}（{row["scale"]:.0%}）完整流程仍有 {p["errors"]} 个编辑错误。'
                         f'首处错误附近的真值为「{err["reference"]}」，输出为「{err["hypothesis"]}」。')
    lines.extend(["","## 复现方法","",
                  "在已安装本地 PaddleOCR 模型的项目根目录运行以下命令。","","~~~sh",
                  ".venv/bin/python scripts/corpus.py",
                  ".venv/bin/python scripts/ablation.py","~~~","",
                  "首轮与复识结果、原始图片哈希、模型和脚本联合摘要见 [实验记录](results.json)。"
                  "使用 --report-only 可直接从现有记录生成本页。",""])
    data["summary"]=summary
    DATA.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/"README.md").write_text("\n".join(lines),encoding="utf-8")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--report-only",action="store_true")
    args=cli.parse_args()
    OUT.mkdir(exist_ok=True,parents=True)
    try:
        data=json.loads(DATA.read_text()) if args.report_only else collect()
        summarize(data)
    finally:
        paddle.stop()
