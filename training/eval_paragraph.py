"""Paired ablation. Same official test cells, same order, same right margin."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from paragraph_data import annotations, chunks, pages, pairs
from scanstar import word, paragraph


def main():
    if paragraph.load() is None:
        raise ValueError("Missing paragraph model")
    annotations('test')
    counts=defaultdict(Counter)
    n=0
    total=0
    for shard in chunks():
        for _,cells,boxes in pages(shard):
            sample=list(pairs(cells,boxes,raw=True))
            n+=bool(sample)
            for a,b,s,t,width,expected in sample:
                first=dict(type="text",source="pdf",bbox=a,text=s)
                second=dict(type="text",source="pdf",bbox=b,text=t)
                for label in ('rules','deployed'):
                    pred=word._continue(first,second,width,use_model=label=='deployed')
                    counts[label]['correct' if pred==expected else ('incorrect_join' if pred else 'incorrect_split')]+=1
                total+=1
    for values in counts.values():
        values['accuracy']=values['correct']/total
    output=dict(pages=n,pairs=total,**counts)
    print(output)
    dest=Path(__file__).resolve().parents[1]/'reports/paragraph'
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'comparison.json').write_text(json.dumps(output,indent=2)+'\n')


if __name__=='__main__':
    main()
