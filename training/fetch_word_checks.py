"""Restore the 12 public olmOCR-Bench PDF regression samples for local evaluation."""
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
BASE="https://huggingface.co/datasets/allenai/olmOCR-bench/resolve/main/bench_data/pdfs/"


def main():
    dest=ROOT/'training/.cache/olmbench'
    dest.mkdir(exist_ok=True,parents=True)
    rows=json.loads((ROOT/'reports/paragraph/olm-samples.json').read_text())
    for row in rows:
        rel=Path(row['path'])
        if len(rel.parts)!=2 or rel.parts[0] not in ('headers_footers','multi_column','old_scans') or rel.suffix!='.pdf':
            raise ValueError('Invalid sample')
        file=dest/rel.name
        if file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest()==row['sha256']:
            continue
        with urlopen(BASE+rel.as_posix(),timeout=60) as r:
            data=r.read(32*1024*1024)
        if hashlib.sha256(data).hexdigest()!=row['sha256']:
            raise ValueError('Unexpected dataset version: '+str(rel))
        file.write_bytes(data)


if __name__=='__main__':
    main()
