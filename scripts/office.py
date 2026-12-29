"""Extract verified Ubuntu packages locally. No sudo or host package changes."""
import concurrent.futures as cf
import hashlib
import pathlib
import shlex
import subprocess
import urllib.parse

base = pathlib.Path(__file__).resolve().parents[1] / ".runtime"
office = base / "office"
debs = base / "debs"
debs.mkdir(exist_ok=True, parents=True)
office.mkdir(exist_ok=True)
p = subprocess.check_output(["apt-get", "--print-uris","--yes","--no-install-recommends","install","libreoffice-writer","poppler-utils"],text=True)
packages = [shlex.split(s) for s in p.splitlines() if s.startswith("'")]

def fetch(row):
    url, file, size, check = row
    path = debs / file
    def ok():
        return path.is_file() and path.stat().st_size == int(size) and hashlib.md5(path.read_bytes()).hexdigest()==check.split(":")[-1]
    for host in ["mirrors.ustc.edu.cn","mirrors.aliyun.com",urllib.parse.urlparse(url).hostname]:
        if ok():
            break
        subprocess.run(["curl","-fsL","--connect-timeout","6","--max-time","140","-o",str(path),"https://"+host+urllib.parse.urlparse(url).path])
    if not ok():
        raise ValueError("Package unavailable: "+file)
    return path

with cf.ThreadPoolExecutor(5) as pool:
    jobs=[pool.submit(fetch,row) for row in packages]
    for job in cf.as_completed(jobs):
        if job.exception():
            print(job.exception(),flush=True)
        else:
            subprocess.run(["dpkg-deb","-x",str(job.result()),str(office)],check=True)
if any(j.exception() for j in jobs):
    raise SystemExit("Check Ubuntu package list freshness before trying again.")
print("Office runtime ready")
