"""Render the generated DOCX in an isolated Writer profile and inspect the PDF."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import suppress
import logging
import os
from pathlib import Path
import signal
import sys
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unicodedata

import pdfplumber


OFFICE = Path(__file__).resolve().parents[1] / ".runtime/office"
PROGRAM = OFFICE / "usr/lib/libreoffice/program"
SYSTEM_PROGRAM = Path("/usr/lib/libreoffice/program")
if sys.platform == "darwin":
    candidates = [
        Path("/Applications/LibreOffice.app/Contents/MacOS"),
        Path.home()/"Applications/LibreOffice.app/Contents/MacOS",
    ]
    binary = shutil.which("soffice")
    if binary:
        candidates.append(Path(binary).parent)
    candidates.append(Path.home()/".cache/codex-runtimes/codex-primary-runtime/dependencies/native/libreoffice-headless/libreoffice/LibreOfficeDev.app/Contents/MacOS")
    PROGRAM = next((p for p in candidates if os.access(p/"soffice",os.X_OK)), candidates[0])

log = logging.getLogger(__name__)


def _convert(source, work, timeout):
    env = os.environ.copy()
    program = PROGRAM if (PROGRAM/"soffice").is_file() else SYSTEM_PROGRAM
    if sys.platform != "darwin" and program == PROGRAM:
        env.update(LD_LIBRARY_PATH=f"{PROGRAM}:{OFFICE}/usr/lib/x86_64-linux-gnu",
                   URE_BOOTSTRAP=f"vnd.sun.star.pathname:{PROGRAM}/fundamentalrc")
    if sys.platform == "darwin":
        env["FONTCONFIG_FILE"] = str(Path(__file__).resolve().with_name("fonts-mac.conf"))
    if sys.platform != "darwin" and (OFFICE/"fonts.conf").exists():
        env["FONTCONFIG_FILE"]=str(OFFICE/"fonts.conf")
    args = [str(program/"soffice"), "-env:UserInstallation="+(work/"profile").as_uri(),
            "--headless", "--norestore", "--convert-to", "pdf:writer_pdf_Export",
            "--outdir", str(work), str(source)]
    # Never attach to another profile. On timeout the soffice wrapper and its
    # worker both need to exit before the task directory can be removed.
    with subprocess.Popen(args, cwd=work, env=env, start_new_session=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as proc:
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            raise


def _letters(text):
    return Counter(c for c in unicodedata.normalize("NFKC", text) if not c.isspace())


def _check_glyphs(chars, w, h):
    """Look for page-edge clipping and coincident glyphs in a sparse 2D grid."""
    bins = defaultdict(list)
    collision, clip = 0, False
    for c in chars:
        if not c["text"].strip():
            continue
        x, y, r, b = c["x0"], c["top"], c["x1"], c["bottom"]
        if min(x, y, w-r, h-b) < -1:
            clip = True
        size = (r-x)*(b-y)
        if size < 1:
            continue
        bucket = (round((x+r)/10), round((y+b)/10))
        for u, v, s, d in bins[bucket][-6:]:
            shared = max(0, min(r, s)-max(x, u))*max(0, min(b, d)-max(y, v))
            if shared > .65*max(size, (s-u)*(d-v)):
                collision += 1
                break
        bins[bucket].append((x, y, r, b))
    return collision >= 2, clip


def _check(pdf_path, pages):
    warnings = []
    expected, rendered = Counter(), Counter()
    expected_images = got_images = 0
    for page in pages:
        for block in page["blocks"]:
            if block.get("math_image") and block["text"] == block.get("source_text"):
                # The bundled Writer uses the image branch of this Word equation.
                expected_images += 1
                continue
            expected.update(_letters(block["text"]))
            expected_images += block["type"] == "image" and not block.get("vector")
    blank, overlap, clipped = [], [], []
    with pdfplumber.open(pdf_path) as pdf:
        if not pdf.pages:
            raise ValueError("No preview pages")
        if len(pdf.pages) != len(pages):
            warnings.append(f"排版后页数从 {len(pages)} 页变为 {len(pdf.pages)} 页，请核对分页。")
        for idx, page in enumerate(pdf.pages):
            text = "".join(c["text"] for c in page.chars)
            got_images += len(page.images)
            rendered.update(_letters(text))
            if not text.strip() and not page.images and (idx >= len(pages) or pages[idx]["blocks"]):
                blank.append(idx+1)
            colliding, crossing = _check_glyphs(page.chars, page.width, page.height)
            if colliding:
                overlap.append(idx+1)
            if crossing:
                clipped.append(idx+1)
            page.close()
    for indices, issue in ((blank, "异常空白"), (overlap, "文字重叠"), (clipped, "文字越界或截断")):
        if indices:
            warnings.append(f"预览第 {'、'.join(map(str, indices[:8]))} 页可能出现{issue}，请核对。")
    if expected_images > got_images:
        warnings.append("预览中的图片数量少于导出内容，请核对插图。")
    # Characters can be in different XML/content-stream orders across columns.
    # Multiset comparison intentionally tolerates this and normalizes ligatures.
    missing = (expected-rendered).total()
    if missing:
        warnings.append(f"预览中有 {missing} 个字符未能匹配，请核对缺字、截断或字体替换。")
    return warnings


def render_docx(target: Path, pages: list[dict]) -> list[str]:
    """Publish only a freshly rendered preview. Never substitute the input PDF."""
    target = Path(target).resolve()
    if target.suffix.lower() != ".docx":
        raise ValueError("预览仅支持 DOCX 文件。")
    preview = target.with_suffix(".pdf")
    if not any((d/"soffice").is_file() for d in (PROGRAM,SYSTEM_PROGRAM)):
        return ["本地预览组件尚未安装，可下载 Word 查看排版。"]
    try:
        with TemporaryDirectory(dir=target.parent, prefix="writer-") as folder:
            work = Path(folder)
            rendered = work / preview.name
            if _convert(target, work, timeout=min(180, 35+len(pages)*2)) or not rendered.is_file():
                return ["预览生成失败，可下载 Word 查看排版。"]
            warnings = _check(rendered, pages)
            rendered.replace(preview)
            return warnings
    except subprocess.TimeoutExpired:
        return ["文档排版预览超时，可下载 Word 查看排版。"]
    except Exception:
        log.exception("Writer preview failed")
        return ["预览校验未通过，请下载 Word 核对文档。"]
