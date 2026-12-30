"""Restore the prebuilt browser UI from a source checkout without Node.js."""
import hashlib
from pathlib import Path
import tempfile
import zipfile

WEB = Path(__file__).resolve().parents[1] / "web"
BUNDLE = WEB / "frontend.zip"
DIST = WEB / "dist"


def prepare():
    # Standalone release packages already contain the expanded files.
    if not BUNDLE.exists():
        if (DIST / "index.html").is_file():
            return
        raise SystemExit("缺少 web/frontend.zip 和 web/dist/index.html，请重新下载完整项目。")
    expected = (WEB / "frontend.sha256").read_text(encoding="ascii").strip()
    if hashlib.sha256(BUNDLE.read_bytes()).hexdigest() != expected:
        raise SystemExit("前端压缩包校验失败，请重新下载 web/frontend.zip 和 web/frontend.sha256。")
    with zipfile.ZipFile(BUNDLE) as archive:
        if "index.html" not in archive.namelist():
            raise SystemExit("前端压缩包缺少 index.html。")
        for item in archive.infolist():
            dest = DIST / item.filename
            if DIST.is_symlink() or not dest.resolve().is_relative_to(DIST.resolve()):
                raise SystemExit("前端资源路径不合法。")
            data = archive.read(item)
            if dest.is_file() and dest.read_bytes() == data:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                tmp.write(data)
            Path(tmp.name).replace(dest)
        print(f"网页资源已校验，共 {len(archive.infolist())} 个文件。")


if __name__ == "__main__":
    prepare()
