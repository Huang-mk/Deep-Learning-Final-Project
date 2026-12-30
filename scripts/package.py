"""Build checked local archives without bundling uploads, venv or evaluation photos."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse
import hashlib
import json
import re
import tempfile

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/"release"
TOP="ScanStar/"
CORE=[
    "README-macOS.md","Start-ScanStar.command","Start-ScanStar-LAN.command",
    "requirements-mac.txt","requirements-paddle-mac.txt",
    ".gitignore",".gitattributes","README.md","HANDOFF.md","Start-ScanStar.cmd",
    "requirements.txt","requirements-paddle.txt","fixtures/README.md","fixtures/demo.pdf",
    "models/orientation.pt","models/orientation.onnx","models/paragraph.npz","models/paddle.sha256.json",
    "web/index.html","web/tsconfig.json","web/package.json","web/package-lock.json",
    "web/README.md","web/QA.md","web/vite.config.ts",
]
FOLDERS=("scanstar","scripts","training","tests","reports","docs",
         "web/public","web/src","web/tests","web/dist")


def members(full):
    names=set(CORE)
    for folder in FOLDERS:
        base=ROOT/folder
        if not base.is_dir():
            raise FileNotFoundError(base)
        for item in base.rglob("*"):
            relative=item.relative_to(ROOT)
            if any(part.startswith(".") or part=="__pycache__" for part in relative.parts):
                continue
            if not item.is_file() or item.suffix in {".log",".pyc",".tmp",".bak"}:
                continue
            if item.is_symlink() or not item.resolve().is_relative_to(base.resolve()):
                raise ValueError(relative)
            names.add(relative.as_posix())
    if full:
        for model in json.loads((ROOT/"models/paddle.sha256.json").read_text()):
            if not re.fullmatch(r"[\w.-]+",model) or ".." in model:
                raise ValueError(model)
            for suffix in ["json","pdiparams","yml"]:
                names.add(f"models/paddle/{model}/inference.{suffix}")
        manifest="fixtures/generated/manifest.json"
        names.add(manifest)
        for item in json.loads((ROOT/manifest).read_text()):
            if not re.fullmatch(r"[a-z]+-(dev|test)-\d+\.(pdf|jpg)",item["path"]):
                raise ValueError("Unexpected fixture filename")
            names.add("fixtures/generated/"+item["path"])
    for key in ["web/dist/index.html","reports/README.md","docs/openapi.json","docs/API.md",
                "reports/defense/index.html","reports/blind/results.json","reports/real/README.md"]:
        if key not in names:
            raise FileNotFoundError(key)
    return sorted(names)


def build(full):
    OUTPUT.mkdir(exist_ok=True)
    archive=OUTPUT/("ScanStar-full.zip" if full else "ScanStar-source.zip")
    names=members(full)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as tmp:
        candidate=Path(tmp)/archive.name
        digests={}
        with ZipFile(candidate,"w",ZIP_DEFLATED,compresslevel=5) as z:
            for name in names:
                path=ROOT/name
                if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                    raise FileNotFoundError(name)
                digests[name]=digest(path)
                z.write(path, TOP+name)
            z.writestr(TOP+"SHA256SUMS","".join(f"{val}  {name}\n" for name,val in digests.items()))
        with ZipFile(candidate) as z:
            assert len(z.namelist())==len(names)+1
            for name,expected in digests.items():
                with z.open(TOP+name) as entry:
                    if hashlib.file_digest(entry,"sha256").hexdigest()!=expected:
                        raise ValueError(name)
        candidate.replace(archive)
    print(archive.name,len(names),"files",archive.stat().st_size,"bytes",flush=True)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--full",action="store_true",help="build both the source and complete archives")
    mode.add_argument("--full-only",action="store_true",help="build only the complete developer handoff archive")
    parser.add_argument("--output",type=Path,default=OUTPUT,help="separate directory for versioned builds")
    opts=parser.parse_args()
    OUTPUT=opts.output
    files=[]
    if not opts.full_only:
        build(False)
        files.append(OUTPUT/"ScanStar-source.zip")
    if opts.full or opts.full_only:
        build(True)
        files.append(OUTPUT/"ScanStar-full.zip")
    (OUTPUT/"SHA256SUMS").write_text("".join(f"{digest(f)}  {f.name}\n" for f in files))
