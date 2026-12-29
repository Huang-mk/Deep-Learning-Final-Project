"""Build DocLayNet line-pair supervision from actual PDF cells and human block IDs."""
from collections import defaultdict
import json
import mmap
import multiprocessing as mp
from pathlib import Path
import sys
from zipfile import ZipFile
import zlib
import struct

import numpy as np
from fetch_layout import Archive, CACHE

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scanstar.paragraph import features

PAGES={}


def annotations(split):
    # The official COCO export is pretty printed. Only retain text boxes in memory.
    with (CACHE/(split+'.json')).open('rb') as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as data:
        start=data.find(b'"images": [')+len(b'"images": ')
        end=data.find(b'],\n  "annotations"',start)
        ids={}
        for row in json.loads(data[start:end+1]):
            if row.get('precedence',0):
                continue
            key=row['file_name'].split('.')[0]
            ids[row['id']]=key
            PAGES[key]=(split,[])
        start=data.find(b'[',end)+1
        last=data.rfind(b']')
        while start<last:
            boundary=data.find(b',\n    {',start+2000000)
            end=last if boundary<0 else boundary
            for entry in json.loads(b'['+data[start:end]+b']'):
                if entry['image_id'] not in ids or entry['category_id'] not in (1,2,4,5,6,8,10,11):
                    continue
                x,y,w,h=entry['bbox']
                PAGES[ids[entry['image_id']]][1].append((x,y,x+w,y+h))
            start=end+1
        print(split,len(ids),flush=True)


def pairs(cells,boxes,raw=False):
    # Match by cell centre; group fragments including style changes on one baseline.
    rows=[]
    for c in cells:
        x,y,w,h=c['bbox']
        s=c['text'].strip()
        if not s or w<1 or h<3 or h>60:
            continue
        cx,cy=x+.5*w,y+.5*h
        for k,(l,t,r,b) in enumerate(boxes):
            if l<=cx<=r and t<=cy<=b:
                rows.append((cy,x,x+w,h,k,s))
                break
    lines=[]
    for cy,x,r,h,k,s in sorted(rows):
        for line in reversed(lines[-6:]):
            if line[4]==k and abs(line[0]-cy)<.37*h:
                line[1]=min(line[1],x)
                line[2]=max(line[2],r)
                line[5]+=' '+s
                break
        else:
            lines.append([cy,x,r,h,k,s])
    for i,(cy,x,r,h,k,s) in enumerate(lines):
        if r-x<1.5*h:
            continue
        for dy,l,u,f,j,txt in lines[i+1:i+16]:
            if dy-cy>3*h:
                break
            if dy-cy<.55*h or max(x,l)>=min(r,u) or abs(l-x)>5*h or f/h>2 or h/f>2:
                continue
            a=(x,cy-h/2,r,cy+h/2)
            b=(l,dy-f/2,u,dy+f/2)
            # Estimate the right margin from neighbouring lines, never from a label.
            right=max([r,u]+[v[2] for v in lines[max(0,i-5):i+6] if abs(v[1]-x)<2*h and v[2]<r+38*h])
            yield (a,b,s,txt,right,k==j) if raw else features(a,b,s,txt,right)+[float(k==j)]
            break


def pages(item):
    path,entries=item
    data=path.read_bytes()
    for offset,length,key,crc in entries:
        start=offset+30+sum(struct.unpack_from('<HH',data,offset+26))
        raw=zlib.decompress(data[start:start+length],-15)
        if zlib.crc32(raw)!=crc:
            raise ValueError("ZIP entry checksum failure")
        obj=json.loads(raw)
        assert obj['metadata']['page_hash']==key
        split,boxes=PAGES[key]
        yield split,obj['cells'],boxes


def convert(item):
    path,_=item
    dataset=defaultdict(list)
    counts=defaultdict(int)
    for split,cells,boxes in pages(item):
        samples=list(pairs(cells,boxes))
        if samples:
            counts[split]+=1
            dataset[split].extend(samples)
    output=path.with_suffix('.npz')
    np.savez(output,**{k:np.asarray(v,dtype=np.float32) for k,v in dataset.items()})
    return dict(counts)


def chunks():
    with ZipFile(Archive('extra')) as z:
        entries={e.header_offset:(e.compress_size,Path(e.filename).stem,e.CRC)
                 for e in z.infolist() if e.filename.endswith('.json') and Path(e.filename).stem in PAGES}
    result=[]
    used=set()
    for path in sorted(CACHE.glob("cells-*.bin"),key=lambda f:-f.stat().st_size):
        begin,end=map(int,path.stem.split('-')[1:])
        group=[(offset-begin,n,key,crc) for offset,(n,key,crc) in entries.items()
               if begin<=offset and offset+n+512<=end and key not in used]
        if group:
            used.update(g[2] for g in group)
            result.append((path,group))
    if not result:
        raise ValueError("Run fetch_layout.py --cells 82000 first")
    return sorted(result)


def main():
    for split in ('train','val','test'):
        annotations(split)
    work=chunks()
    counts=defaultdict(int)
    with mp.get_context("fork").Pool(4) as pool:
        for i,result in enumerate(pool.imap(convert,work)):
            for k,n in result.items():
                counts[k]+=n
            print(i+1,len(work),dict(counts),flush=True)
    (CACHE/'shards.json').write_text(json.dumps([path.with_suffix('.npz').name for path,_ in work]))
    (CACHE/'pages.json').write_text(json.dumps(counts))


if __name__=='__main__':
    main()
