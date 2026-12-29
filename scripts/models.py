"""Fetch official local inference models from Paddle's model repository."""
import concurrent.futures
import hashlib
import pathlib
import subprocess
import tarfile
import tempfile
import json

base = pathlib.Path(__file__).resolve().parents[1]
root = base / "models" / "paddle"
root.mkdir(parents=True, exist_ok=True)
versions = ["paddle3.0.0", "paddle3.0.0b2", "paddle3.1.0"]
names = ["PP-OCRv5_mobile_det", "PP-OCRv5_server_rec", "PP-DocLayout-S", "UVDoc", "SLANet_plus", "PP-DocBlockLayout"]
lock = base / "models" / "paddle.sha256.json"
checksums = json.loads(lock.read_text()) if lock.exists() else {}

def complete(folder):
    return all((folder/("inference."+ext)).is_file() and (folder/("inference."+ext)).stat().st_size
               for ext in ("pdiparams","json","yml"))


def fetch(name):
    dst = root / name
    if complete(dst) and name in checksums:
        return
    with tempfile.TemporaryDirectory(dir=root) as folder:
        file = pathlib.Path(folder)/"model.tar"
        for v in versions:
            url = f"https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/{v}/{name}_infer.tar"
            if subprocess.run(["curl","--fail","--silent","--location","--retry","2","--max-time","180","-o",str(file),url]).returncode:
                continue
            sha = hashlib.sha256(file.read_bytes()).hexdigest()
            if name in checksums and checksums[name]!=sha:
                raise ValueError("Checksum mismatch: "+name)
            with tarfile.open(file) as tar:
                tar.extractall(folder, filter="data")
            src=next(pathlib.Path(folder).glob("*/inference.pdiparams")).parent
            if not complete(src) or dst.is_symlink():
                raise ValueError("Invalid model directory: "+name)
            if dst.exists():
                for part in ("inference.pdiparams","inference.json","inference.yml"):
                    (src/part).replace(dst/part)
            else:
                src.rename(dst)
            checksums[name]=sha
            print(name, v, sha,flush=True)
            return
    print("Unavailable:", name,flush=True)

with concurrent.futures.ThreadPoolExecutor(3) as pool:
    list(pool.map(fetch,names))
if not lock.exists() or json.loads(lock.read_text())!=checksums:
    lock.write_text(json.dumps(checksums,indent=2,sort_keys=True)+"\n")
if not all(complete(root/n) for n in names):
    raise SystemExit(1)
