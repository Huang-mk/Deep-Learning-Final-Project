"""Measure actual DOCX content, Word table coordinates and Writer preview quality.

Run dev before freezing the converter, then run test once with the same code.
The fixed test split is never used as a parameter source by ScanStar.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import threading
from tempfile import TemporaryDirectory
from time import perf_counter
import unicodedata

import pdfplumber
import psutil
from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.oxml.ns import qn
from docx.table import Table
from rapidfuzz.distance import Levenshtein

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scanstar.engine import parse
from scanstar.fidelity import render as render_docx
from scanstar.word import write_docx

KINDS = ("native", "column", "table")


@contextmanager
def memory():
    """Process tree RSS upper bound, including shared runtime libraries."""
    parent, stop = psutil.Process(), threading.Event()
    peak = [0]
    def sample():
        while not stop.is_set():
            rss = 0
            for proc in [parent, *parent.children(recursive=True)]:
                try:
                    rss += proc.memory_info().rss
                except psutil.Error:
                    pass
            peak[0] = max(peak[0], rss)
            stop.wait(.1)
    watcher = threading.Thread(target=sample, daemon=True)
    watcher.start()
    try:
        yield peak
    finally:
        stop.set()
        watcher.join()


def normalized(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def read_table(table):
    """Word repeats spanning cells through row.cells. Count each origin once."""
    seen = set()
    rows = []
    for row in table.rows:
        values = [""] * row.grid_cols_before
        for cell in row.cells:
            values.append("" if cell._tc in seen else cell.text)
            seen.add(cell._tc)
        rows.append(values + [""] * row.grid_cols_after)
    return rows


def read_docx(file):
    document = Document(file)
    sections = list(document.sections)
    idx = 0
    result = []

    def begin():
        nonlocal texts, cells
        texts = [p.text for p in sections[idx].header.paragraphs]
        cells = []

    def finish():
        texts.extend(p.text for p in sections[idx].footer.paragraphs)
        result.append(("\n".join(texts), cells))

    texts, cells = [], []
    begin()
    for item in document.iter_inner_content():
        if isinstance(item, Table):
            table = read_table(item)
            texts.extend("\t".join(row) for row in table)
            cells.extend(table)
        else:
            texts.append(item.text)
            if item._p.pPr is None or item._p.pPr.sectPr is None:
                continue
            if sections[idx+1].start_type == WD_SECTION_START.NEW_PAGE:
                finish()
                idx += 1
                begin()
            else:
                idx += 1
    finish()
    columns = sum(s._sectPr.find(qn("w:cols")) is not None and
                  s._sectPr.find(qn("w:cols")).get(qn("w:num")) == "2" for s in sections)
    return result, columns, len(document.inline_shapes)


def compare(expected, actual, index):
    ref, hyp = normalized(expected["text"]), normalized(actual[0])
    grid, output = expected.get("cells", []), actual[1]
    ops = Levenshtein.editops(ref, hyp)
    match = total = visible = visible_ok = 0
    for i, row in enumerate(grid):
        for j, value in enumerate(row):
            ok = i < len(output) and j < len(output[i]) and normalized(output[i][j]) == normalized(value)
            match += ok
            total += 1
            if value:
                visible += 1
                visible_ok += ok
    extra = sum(max(0, len(row)-(len(grid[i]) if i < len(grid) else 0)) for i, row in enumerate(output))
    result = dict(page=index+1, chars=len(ref), errors=len(ops), cells=total, correct=match,
                  nonempty=visible, nonempty_correct=visible_ok, extra_cells=extra,
                  table_style=expected.get("table_style"))
    if ops:
        op = ops[0]
        result["first_diff"] = dict(type=op.tag, expected=ref[max(0,op.src_pos-10):op.src_pos+12],
                                    actual=hyp[max(0,op.dest_pos-10):op.dest_pos+12])
    return result


def measure(item, base, work):
    start = perf_counter()
    src = base/item["path"]
    target = work/(src.stem+".docx")
    pages = [parse(src, i, work) for i in range(len(item["pages"]))]
    write_docx(pages, target)
    generation = perf_counter()-start
    warnings = render_docx(target, pages,src)
    exported, columns, figures = read_docx(target)
    preview_count = 0
    if target.with_suffix(".pdf").is_file():
        with pdfplumber.open(target.with_suffix(".pdf")) as preview:
            preview_count = len(preview.pages)
    checks = [compare(gt, exported[i] if i < len(exported) else ("", []), i)
              for i, gt in enumerate(item["pages"])]
    elapsed = perf_counter() - start
    with pdfplumber.open(src) as pdf:
        for check, expected, page in zip(checks, item["pages"], pdf.pages):
            check["direct_errors"] = Levenshtein.distance(
                normalized(expected["text"]), normalized(page.extract_text() or ""))
    return dict(path=item["path"], kind=item["kind"], pages=checks, generated_pages=len(exported),
                preview_pages=preview_count, double_columns=columns, images=figures,
                preview_warnings=warnings, page_warnings=[p["warnings"] for p in pages],
                seconds_docx=round(generation, 3), seconds_total=round(elapsed, 3))


def totals(items):
    checks = [p for item in items for p in item["pages"]]
    result = {key:sum(p[key] for p in checks) for key in
              ("errors", "chars", "cells", "correct", "nonempty", "nonempty_correct", "extra_cells", "direct_errors")}
    result.update(docs=len(items), pages=len(checks), preview_pages=sum(i["preview_pages"] for i in items),
                  preview_alerts=sum(bool(i["preview_warnings"]) for i in items),
                  two_column_sections=sum(i["double_columns"] for i in items),
                  figures=sum(i["images"] for i in items), seconds_total=round(sum(i["seconds_total"] for i in items),2))
    if items:
        worst = max(items, key=lambda i: sum(p["errors"] for p in i["pages"]) / max(1,sum(p["chars"] for p in i["pages"])))
        result.update(peak_mib=max(i["peak_mib"] for i in items),
                      slowest=max(items,key=lambda i:i["seconds_total"])["path"],
                      worst=worst["path"] if result["errors"] else None,
                      failed=sum(bool(i["preview_warnings"]) or len(i["pages"]) != i["generated_pages"]
                                 or any(p["errors"] or p["cells"] != p["correct"] or p["extra_cells"]
                                        for p in i["pages"]) for i in items))
    return result


def report(out):
    rows = ["# ScanStar 转换验收", "",
            "以生成文档的独立真值为基准，重开实际 DOCX 后按页读取页眉、正文、原生表格和页脚。"
            "正文按 Unicode NFKC 规范化并忽略空白，以插入、删除、替换总数除以真值字符数计算错误率。"
            "表格按行列坐标逐格比较，跨列合并位置计空位，另列非空单元格成绩。", "",
            "|样本|类型|文件|页|字符错误 / 总数|字符准确率|单元格正确 / 总数|非空单元格|预览页|预览警告文件数|",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    versions = set()
    performance = ["|样本|类型|普通提取错误率|导出错误率|有差异文件数 / 总数|用时合计（秒）|峰值 RSS（MiB）|最慢文件|字符错误率最高|",
                   "|---|---|---:|---:|---:|---:|---:|---|---|"]
    for split in ("dev", "test"):
        file = out/f"{split}.json"
        if not file.exists():
            continue
        data = json.loads(file.read_text(encoding="utf-8"))
        versions.add(data["revision"])
        for kind, t in data["totals"].items():
            if not t["chars"]:
                continue
            score = f"{100*(1-t['errors']/t['chars']):.3f}%"
            cells = f"{t['correct']}/{t['cells']}" if t["cells"] else "—"
            nonempty = f"{t['nonempty_correct']}/{t['nonempty']}" if t["nonempty"] else "—"
            rows.append(f"|{split}|{kind}|{t['docs']}|{t['pages']}|{t['errors']}/{t['chars']}|"
                        f"{score}|{cells}|{nonempty}|{t['preview_pages']}|{t['preview_alerts']}|")
            if "direct_errors" in t:
                performance.append(f"|{split}|{kind}|{100*t['direct_errors']/t['chars']:.3f}%|"
                                   f"{100*t['errors']/t['chars']:.3f}%|{t['failed']}/{t['docs']}|"
                                   f"{t['seconds_total']}|{t['peak_mib']}|{t['slowest']}|{t['worst'] or '无错字'}|")
    rows.extend(["", "## 版面重建对照及运行开销", "", *performance, "",
                 "普通提取使用 pdfplumber 的默认文本顺序，导出评估会重新打开 Word 文件。"
                 "文档出现字符或网格差异、页数不符或预览警告，均记为有差异。"
                 "用时包含模型初始化、导出、重新打开及预览，比对基线另测。每 0.1 秒采集主进程与子进程 RSS 总和，"
                 "含常驻模型和共享库，存在重复计数。"])
    rows.extend(["", "预览由项目内的 LibreOffice 渲染，自动检查页数、异常空白、重叠文字、越界、缺字及插图数量。"
                 "这些检查只能提示可能的排版问题，不能证明视觉完全一致。所有样本由脚本生成，未覆盖真实论文或用户文件。", "",
                 "测试脚本、转换器及真值清单的联合摘要如下。", "", *[f"- `{v}`" for v in sorted(versions)], "",
                 "执行 `.venv/bin/python scripts/eval_layout.py --split dev` 后再以 `--split test` 运行保留集。"
                 "添加 `--keep` 可在 `.runtime/layout-eval/` 查看实际 Word 和预览文件。", "",
                 "本机 Microsoft Word 独立打开、编辑、保存与重开的人工验收记录见 [Word 兼容性记录](word-compatibility.md)。", ""])
    (out/"README.md").write_text("\n".join(rows), encoding="utf-8")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--split", choices=("dev", "test"), required=True)
    cli.add_argument("--keep", action="store_true")
    cli.add_argument("--manifest", type=Path, default=ROOT/"fixtures/generated/manifest.json")
    cli.add_argument("--out", type=Path, default=ROOT/"reports/layout")
    args = cli.parse_args()
    items = json.loads(args.manifest.read_text(encoding="utf-8"))
    docs = []
    digest = hashlib.sha256()
    for src in [Path(__file__), args.manifest, ROOT/"models/paragraph.npz",
                *(ROOT/"scanstar"/f"{n}.py" for n in ("layout","word","preview","fidelity","paragraph",
                                                       "typography","shapes","equations","table_ink"))]:
        digest.update(src.read_bytes())
    revision = digest.hexdigest()
    for item in items:
        if item["kind"] not in KINDS or item["split"] != args.split:
            continue
        folder = ROOT/".runtime/layout-eval"/args.split/Path(item["path"]).stem
        if args.keep:
            folder.mkdir(parents=True, exist_ok=True)
        with nullcontext(folder) if args.keep else TemporaryDirectory() as tmp:
            with memory() as peak:
                result = measure(item, args.manifest.parent, Path(tmp))
        result["peak_mib"] = round(peak[0]/(1024*1024),1)
        docs.append(result)
        print(item["path"], totals([result]), result["preview_warnings"], flush=True)
    if not docs:
        raise SystemExit("No matching files")
    metrics = {kind:totals([item for item in docs if item["kind"] == kind]) for kind in KINDS}
    args.out.mkdir(parents=True, exist_ok=True)
    payload = dict(split=args.split, revision=revision, totals=metrics, documents=docs)
    (args.out/f"{args.split}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    report(args.out)


if __name__ == "__main__":
    main()
