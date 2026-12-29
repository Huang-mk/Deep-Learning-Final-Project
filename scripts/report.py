"""Aggregate existing ScanStar measurements without loading models or altering raw data."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import ast
import hashlib
import json

OUT = Path(__file__).resolve().parents[1] / "reports"
NAMES = dict(native="原生正文", column="双栏", table="表格", scan="清晰扫描",
             mixed="图文混合", compressed="已压缩", hidden="带隐藏文字层", photo="模拟拍照",
             stress="连续混合文档", blank="空白", damaged="损坏", encrypted="加密")
NOT_RUN = "—"


def load(name):
    return json.loads((OUT/name).read_text(encoding="utf8"))


def write(name, lines):
    (OUT/name).write_text("\n".join(lines)+"\n", encoding="utf8")


def pct(n, total):
    return f"{n/total:.3%}" if total else NOT_RUN


def fail(n, total):
    return f"{n}/{total} ({n/total:.0%})" if total else NOT_RUN


def table(lines, header, rows):
    lines.extend(["", "| " + " | ".join(header) + " |", "|" + "---|"*len(header)])
    for row in rows:
        assert len(row) == len(header)
        lines.append("| " + " | ".join(str(v) for v in row) + " |")
    lines.append("")


def corpus():
    src = (OUT.parent/"scripts/corpus.py").read_text(encoding="utf8")
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "GROUPS":
            groups = ast.literal_eval(node.value)
            break
    else:
        raise ValueError("文档库分组缺失")
    return groups


def blind():
    refs = {r["name"]:r for r in load("blind/expected.json")}
    cases = load("blind/results.json")["cases"]
    assert len(refs) == len(cases) == 3
    labels = dict(inventory="器材归还单", street="双栏随笔", shore="中英文清晰扫描")
    lines = ["# 补充盲测 · 三份新文档", "",
        "制作器材归还单、双栏随笔和中英文野外记录三份单页材料。在第一次转换之前固定文本顺序、单元格内容及坐标，写出[预期结果](expected.json)。三份材料使用独立版式与文本，没有参与模型训练或前几轮规则修复。清晰扫描件由灰度图生成，全页没有文字层。", "",
        "通过系统的 PDF 转 Word 任务处理原件，重开生成的 DOCX，依次读取页眉、正文、原生表格和页脚。统一使用 Unicode NFKC 并去除空白。按文档汇总 Levenshtein 编辑距离，表格另按行列核对内容。"]
    rows = []
    for c in cases:
        name = c["name"]
        for suffix, key in [("pdf","source_hash"),("docx","word_hash")]:
            assert hashlib.sha256((OUT/f"blind/{name}.{suffix}").read_bytes()).hexdigest() == c[key]
        assert refs[name]["source_hash"] == c["source_hash"]
        links = f"[原稿]({name}.pdf) · [Word]({name}.docx)"
        if c["preview_pages"]:
            links += f" · [预览]({name}-preview.pdf)"
        rows.append([labels[name], links, f'{c["errors"]}/{c["chars"]}', f'{c["cer"]:.2%}',
                     f'{c["correct"]}/{c["total"]}' if c["total"] else NOT_RUN,
                     c["preview_pages"], len(c["warnings"]), c["elapsed_s"], c["peak_mib"]])
    table(lines,["样本","文件","错误 / 字符","CER","单元格","预览页","提示数","转换秒数","峰值 MiB"], rows)
    extra = next(c for c in cases if c["name"]=="inventory")
    edit = "通过" if extra["can_edit_table"] else "失败"
    chars, errors = (sum(c[k] for c in cases) for k in ("chars", "errors"))
    lines.extend([f"共 {chars} 个规范化字符，{errors} 次编辑，字符准确率 {pct(chars-errors, chars)}。表格编辑验证{edit}。测试在 Word 文件副本中使用 python-docx 改写单元格并追加一行，保存并重开后核对两处内容。另见[本机 Microsoft Word 测试](../layout/word-compatibility.md)。", "",
        "**首轮视觉复核。** 并排查看三张原稿与 LibreOffice 预览，未见整段缺失或单元格文字重叠。归还单的单元格左侧留白缩小，双栏随笔右栏标题较左栏下移约一行，扫描件标题字重有所增加。上述差异不影响字符计分。", "",
        "转换时间从开始执行任务计至导出和预览结束，内存抽样还包括重开文件验证阶段。原始文件、识别文本、程序版本摘要和时间见[首次结果](results.json)。仅三份合成材料，不能反映真实论文、复杂合同或低清照片的总体效果。", "",
        "在项目根目录运行 `.venv/bin/python scripts/blind_check.py` 可复测。再次运行写入带时间戳的单独目录，汇总始终指向首次记录。"])
    write("blind/README.md", lines)
    return chars, errors


def ocr_measure(records):
    pages = [p for doc in records for p in doc["pages"]]
    docs = [doc["docx"] for doc in records if "docx" in doc]
    def counts(rows):
        ref = sum(p["ref"] for p in rows)
        errors = sum(p["errors"] for p in rows)
        return ref, errors
    ref, errors = counts(pages)
    dest, out_errors = counts(docs)
    by_doc = []
    for d in records:
        n, e = counts(d["pages"])
        if n and e:
            by_doc.append((e/n, d["path"]))
    worst = max(by_doc) if by_doc else None
    kind = records[0]["kind"]
    rejected = kind in ("encrypted", "damaged")
    failed = sum(bool(d.get("failure")) or (bool(d.get("rejected")) != rejected) or
                 (not rejected and "docx" not in d) for d in records)
    return dict(files=len(records), pages=len(pages), chars=ref, errors=errors, dest=dest,
                out_errors=out_errors, seconds=sum(r["seconds"] for r in records),
                peak=max(r["peak_rss_mib"] for r in records),
                worst=f"{worst[1]} ({worst[0]:.3%})" if worst else NOT_RUN,
                slowest=max(records,key=lambda d:d["seconds"])["path"], failed=failed,
                previews=sum(bool(d.get("has_preview")) for d in records),
                warnings=sum(bool(d.get("preview")) for d in records))


def compression(lines, groups):
    by_kind = defaultdict(list)
    records = load("compression/test.json")
    for d in records:
        by_kind[d["kind"]].append(d)
    rows = []
    total = same = failed = 0
    for kind in ("scan","mixed","hidden","compressed","native","column","table","blank"):
        docs = by_kind[kind]
        expected = (groups[kind][0]+1)//2
        pages = expected*groups[kind][1]
        assert len(set(d["source"] for d in docs)) == len(docs) == expected
        total += pages
        identical = sum(d["results"]["lossless"]["identical"] for d in docs)
        same += identical
        faults = sum(d["results"]["lossless"]["identical"]!=groups[kind][1] or
                     any(v["bytes"]>d["input"] or v["pages"]!=groups[kind][1]
                         for v in d["results"].values()) for d in docs)
        failed += faults
        savings = [f'{median(d["results"][mode]["saved"] for d in docs):.2%}'
                   for mode in ("lossless","balanced","strong")]
        low = min((d["results"]["balanced"]["saved"],d["source"]) for d in docs)
        rows.append([NAMES[kind], f"{expected} / {pages}", *savings, f"{identical}/{pages}",
                     fail(faults,expected), f"{sum(d['seconds'] for d in docs):.2f}",
                     max(d["peak_mb"] for d in docs), f"{low[1]} ({low[0]:.2%})"])
    lines.extend(["## PDF 压缩", "",
        f"[三档结果](compression/test.json)覆盖 {len(records)} 份、{total} 页。无损档同参数渲染逐像素一致 {same}/{total} 页。三档合计有 {failed} 份文档在输出体积、页数或无损渲染检查中出现异常。执行脚本另断言各页尺寸和提取文本保持一致。"])
    table(lines,["类型","文件 / 页","无损节省","均衡节省","强力节省","无损像素一致","异常文件率","累计秒","峰值 MiB","均衡节省最少"],rows)
    lines.extend(["各档节省率取逐份文件的中位数，包含退回较轻档位和保留原件的结果。耗时包含三档处理、渲染及质量复核。内存为主进程运行至该文件时的历史最高 RSS，同一进程内后续文件可能沿用前面的峰值。", "",
                  "### 扫描件可读性"])
    rows = []
    for m, label, limit in [("balanced","均衡",1),("strong","强力",3)]:
        checks=[(d["source"],d["results"][m]) for d in by_kind["scan"]]
        chars, errors, change = (sum(v[k] for _,v in checks) for k in ("ocr_chars","ocr_baseline_errors","ocr_error_delta"))
        worst = max((v["ocr_error_delta"]/v["ocr_chars"],name) for name,v in checks)
        rows.append([label,chars, f"{errors} → {errors+change}",f"{errors/chars:.3%} → {(errors+change)/chars:.3%}",
                     f"{100*change/chars:+.3f}",f"≤{limit}",f"{worst[1]} ({worst[0]*100:+.3f})"])
    table(lines,["档位","参考字符","编辑数","压缩前后 CER","变化百分点","上限百分点","最大增幅样本（百分点）"],rows)
    lines.extend(["用同一轻量识别器在压缩前后按已知方向转正的整页渲染图上与真值逐页比较，再按参考字符加权。脚本移除空白。该指标独立于应用在压缩时对密集区域进行的识别差异检查。小样本出现负变化时，不能推断压缩能普遍提高 OCR 准确率。", ""])
    return median(d["results"]["balanced"]["saved"] for d in by_kind["scan"]),same,total

def main():
    groups=corpus()
    bchars,berrors = blind()
    layout=load("layout/test.json")["totals"]
    records = {k:load(f"ocr/{k}-test.json")["records"] for k in NAMES if k not in layout}
    ocr = {k:ocr_measure(d) for k,d in records.items()}
    for k,d in ocr.items():
        assert d["files"]==(groups[k][0]+1)//2, f"{k} 测量不完整"
    synthetic, actual = [load(f"orientation/multiview-{k}.json") for k in ("synthetic","holdout")]
    assert synthetic["onnx_sha256"]==actual["onnx_sha256"]
    direction=[]
    for label,d in (("合成测试",synthetic),("公开实拍",actual)):
        correct=sum(r[i] for i,r in enumerate(d["confusion"]))
        direction.append([label,d["n_originals"],f"{correct}/{d['n_views']}",pct(correct,d["n_views"]),
                          d["below_threshold"],d["latency_median_ms"],d["latency_p95_ms"]])
    scan,stress = ocr["scan"],ocr["stress"]
    native, cells = layout["native"],layout["table"]
    comp=[]
    saving,same,total=compression(comp,groups)
    lines=["# ScanStar 测试与实验报告","",
        f"合成文档库共 {sum(a for a,b in groups.values())} 份、{sum(a*b for a,b in groups.values())} 页，包含开发和测试两组。下文按任务列出实际测试子集，同一份 PDF 可用于多个功能。开发期间已查看过部分测试错误并修复，原测试组按回归测试报告。另以全新内容和版式进行[三份补充盲测](blind/README.md)，{bchars} 个字符中有 {berrors} 次编辑。", "",
        "**真实手机端验收仍未完成。** [公开实拍 OCR 抽样](real/README.md)单独记录少量照片的英文区域，不足以确认日常手机拍照的整体准确率。合成拍照、浏览器触控视口和方向判定各自测量不同能力。", "",
        "## 核心验收对照"]
    table(lines,["项目","目标","当前观测","范围"],[
        ["方向分类","≥98%",direction[0][3],f"{synthetic['n_originals']} 张合成原稿，各四方向"],
        ["清晰印刷 OCR","≥98%",pct(scan["chars"]-scan["errors"],scan["chars"]),f"{scan['pages']} 页清晰合成扫描"],
        ["手机拍照 OCR","≥92%","待实机评测","[公开实拍抽样](real/README.md)"],
        ["原生正文转 Word","≥99.5%",pct(native["chars"]-native["errors"],native["chars"]),f"{native['pages']} 页正文"],
        ["清晰扫描转 Word","≥97%",pct(scan["dest"]-scan["out_errors"],scan["dest"]),f"{scan['dest']} 个参考字符"],
        ["简单表格","≥95%",f"{cells['correct']}/{cells['cells']}",f"非空单元格 {cells['nonempty_correct']}/{cells['nonempty']}"],
        ["段落和表格编辑","必须通过","改段、插行、保存重开成功","[本机 Word 单份样例](layout/word-compatibility.md)"],
        ["扫描件均衡节省中位数","≥30%",f"{saving:.2%}",f"{scan['files']} 份文件"],
        ["无损像素一致","全部",f"{same}/{total} 页","PDFium 固定参数渲染"],
        ["扫描文字 CER 增幅","均衡 ≤1、强力 ≤3 个百分点","见下方扫描件可读性","按整页真值计分"],
        ["连续混合文档","30 页无崩溃", f"{stress['pages']} 页，处理失败 {stress['failed']} 份",f"{stress['seconds']:.2f} 秒，峰值 {stress['peak']} MiB"],
        ["电脑与手机全流程","均通过","真机待测","[浏览器测试步骤](../web/README.md)"]])
    lines.extend(["## 自训方向模型", "",
        "原稿按模板分组后再旋转。四个视角共享同一来源，统计时同时给出原稿数。低置信度指最高分低于 0.65。"])
    table(lines,["数据","原稿","正确 / 样本","正确率","低置信度","中位毫秒","P95 毫秒"],direction)
    lines.extend(["[训练曲线、混淆矩阵和单视角对照](orientation/README.md) · [方向、增强与复识消融](ablation/README.md)", "",
                  "## PDF 转 Word 和文字识别", "",
                  "字符错误率 CER 为插入、删除、替换总次数除以参考字符数，准确率取 1 减 CER。对识别和 DOCX 文本统一执行 Unicode NFKC 并去空白。按参考字符数加权，不能用来证明字体、间距、图表和分页完全一致。", "",
                  "### 原生版面"])
    rows=[]
    for k,d in layout.items():
        rows.append([NAMES[k], f"{d['docs']} / {d['pages']}", f"{d['errors']}/{d['chars']}",
                     pct(d["direct_errors"],d["chars"]),pct(d["errors"],d["chars"]),
                     fail(d["failed"],d["docs"]),d["seconds_total"],d["peak_mib"],d["worst"] or NOT_RUN,d["slowest"]])
    table(lines,["类型","文件 / 页","导出错误 / 字符","直接提取 CER","重开 DOCX CER","差异文件率","累计秒","峰值 MiB","最高 CER 样本","最慢文件"], rows)
    lines.extend(["[版面测试详情](layout/README.md)对照默认提取顺序和结构重建结果。出现字符或表格差异、预览页数异常或预览警告均计入差异文件。全组无错字时不指定最差样本。", "",
                  "### 扫描、混合及异常材料"])
    rows=[]
    for k,d in ocr.items():
        rows.append([f"[{NAMES[k]}](ocr/{k}-test.json)", f"{d['files']} / {d['pages']}",
                     f"{d['errors']}/{d['chars']}" if d["chars"] else NOT_RUN,
                     pct(d["errors"],d["chars"]),pct(d["out_errors"],d["dest"]),
                     fail(d["failed"],d["files"]),f"{d['seconds']:.2f}",d["peak"] or NOT_RUN,
                     d["worst"],d["slowest"]])
    table(lines,["类型","文件 / 处理页","页面错误 / 字符","页面 CER","重开 DOCX CER","流程失败率","累计秒","峰值 MiB","最高页面 CER 文件","最慢文件"],rows)
    lines.extend(["页面按文字块顺序逐页核对，DOCX 按文档重开核对。图文和隐藏层可直接取用原生文字，不能与整页 OCR 混计。最高页面 CER 文件按该文件页级总错误数除以参考字符数选取。错误字符不计为流程失败，损坏与加密材料以预期拒绝为成功，无参考文字或未采到内存时填横线。", "",
        f"连续混合文档预览生成 {stress['previews']}/{stress['files']} 份，出现预览提示 {stress['warnings']} 份。原生、混合及盲测的峰值按主进程和子进程 RSS 抽样求和，可能重复计算共享内存，也可能漏掉瞬时尖峰。各组在不同时间测量，包含加载与导出开销，机器负载不同。", "",
        "清晰扫描样本中出现数字 1 与大写 I 的混淆，涉及金额、日期和编号应逐项核对。[逐页原始记录](ocr/scan-test.json)保留了具体的编辑操作。", ""])
    lines.extend(comp)
    lines.extend(["## 复核", "",
        "各组原始记录由不同轮次的程序生成，部分记录包含版本摘要。[早期记录](baseline/)保留修复前的结果。位于项目根目录时，执行 `python3 scripts/report.py` 从现有记录重建本页和盲测说明，无需重新推理。重跑下列完整回归将更新对应测试记录，建议在项目副本执行。","",
        "```bash", ".venv/bin/python scripts/corpus.py", ".venv/bin/python scripts/eval_layout.py --split test",
        ".venv/bin/python scripts/eval_ocr.py --split test", ".venv/bin/python scripts/eval_compress.py --split test",
        "python3 scripts/report.py", "```"])
    write("README.md",lines)


if __name__=="__main__":
    main()

