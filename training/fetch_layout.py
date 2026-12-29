"""Fetch only requested DocLayNet 1.0 annotations and paired PDFs, never a full ZIP."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
import time
from zipfile import ZipFile

BASE = "https://codait-cos-dax.s3.us.cloud-object-storage.appdomain.cloud/dax-doclaynet/1.0.0/"
CACHE = Path(__file__).resolve().parent / ".cache" / "doclaynet"


class Archive(io.RawIOBase):
    def __init__(self, name):
        self.name = name
        self.url = BASE + f"DocLayNet_{name}.zip"
        self.pos = 0
        self.window = None
        index = CACHE / (name+".tail")
        info = CACHE / (name+".length")
        if not info.exists():
            with urlopen(Request(self.url, method='HEAD'), timeout=60) as r:
                info.write_text(r.headers['Content-Length'])
        self.size = int(info.read_text())
        self.start = self.size - (14 if name=='core' else 24)*1024**2
        if not index.exists():
            index.write_bytes(self.fetch(self.start, self.size))
        self.tail = index.read_bytes()
        if len(self.tail) != self.size-self.start:
            raise IOError("Incomplete index")

    def fetch(self, start, end):
        print(self.name, start, end-start, flush=True)
        for i in range(3):
            try:
                req=Request(self.url, headers={'Range':f'bytes={start}-{end-1}'})
                with urlopen(req,timeout=100) as response:
                    if response.status!=206 or not response.headers['Content-Range'].startswith(f'bytes {start}-'):
                        raise IOError("Server did not return requested range")
                    data=response.read(end-start)
                    if len(data)!=end-start:
                        raise IOError("Short range")
                    return data
            except OSError:
                if i==2:
                    raise
                time.sleep(1+i)

    def tell(self):
        return self.pos

    def seek(self,offset,whence=0):
        self.pos=(0,self.pos,self.size)[whence]+offset
        return self.pos

    def read(self,n=-1):
        start=self.pos
        end=self.size if n<0 else min(self.size,start+n)
        self.pos=end
        if start>=self.start:
            return self.tail[start-self.start:end-self.start]
        if self.window is not None:
            base,buf=self.window
            if base<=start and end<=base+len(buf):
                return buf[start-base:end-base]
        return self.fetch(start,end)


def fetch_cells(count):
    """Each chunk starts at a local ZIP header. No images or fonts are fetched."""
    archive=Archive("extra")
    with ZipFile(archive) as z:
        entries=[e for e in z.infolist() if e.filename.startswith("JSON/") and e.filename.endswith(".json")][:count]
    def one(batch):
        start=batch[0].header_offset
        end=batch[-1].header_offset+batch[-1].compress_size+512
        path=CACHE/f"cells-{start}-{end}.bin"
        if not path.exists() or path.stat().st_size!=end-start:
            tmp=path.with_suffix(".part")
            tmp.write_bytes(archive.fetch(start,end))
            tmp.replace(path)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one,[entries[i:i+2500] for i in range(0,len(entries),2500)]))


def extract(name, selected):
    archive=Archive(name)
    with ZipFile(archive) as z:
        entries=[e for e in z.infolist() if not e.is_dir() and selected(e.filename)]
        print(name, len(entries), [e.filename for e in entries[:3]], flush=True)
        for e in entries:
            dest=CACHE/Path(e.filename).name
            if dest.exists() and dest.stat().st_size==e.file_size:
                continue
            start=e.header_offset
            buf=archive.fetch(start,min(archive.size,start+e.compress_size+2048))
            archive.window=(start,buf)
            data=z.read(e)  # zipfile verifies the member CRC.
            archive.window=None
            dest.write_bytes(data)
            print(dest.name, len(data),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--pairs',type=int,default=0)
    cli.add_argument('--cells',type=int,default=0)
    args=cli.parse_args()
    CACHE.mkdir(parents=True,exist_ok=True)
    if args.cells:
        fetch_cells(args.cells)
    elif args.pairs:
        items=json.loads((CACHE/'test.json').read_bytes())['images']
        chosen={}
        for p in items:
            names=chosen.setdefault(p['doc_category'],set())
            if len(names)<args.pairs:
                names.add(Path(p['file_name']).stem)
        names=set().union(*chosen.values())
        extract('extra', lambda s: s.endswith('.pdf') and Path(s).stem in names)
    else:
        extract('core', lambda s: s.startswith('COCO/') and s.endswith('.json'))
